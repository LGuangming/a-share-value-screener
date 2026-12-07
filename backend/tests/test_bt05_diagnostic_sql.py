"""Execute the actual diagnostic SQL against small Parquet fixtures."""
import ast
import tempfile
import unittest
from datetime import date,timedelta
from pathlib import Path
import duckdb

ROOT=Path(__file__).resolve().parents[2]
def sqls(name):
    tree=ast.parse((ROOT/"ops/research"/name).read_text())
    return [node.value for node in ast.walk(tree) if isinstance(node,ast.Constant)
            and isinstance(node.value,str) and ("SELECT " in node.value or "WITH e AS" in node.value)]
def find(name,fragment):
    return next(q for q in sqls(name) if fragment in q)
def horizon_sql(name,h):
    tree=ast.parse((ROOT/"ops/research"/name).read_text())
    node=next(n for n in ast.walk(tree) if isinstance(n,ast.JoinedStr) and
              any(isinstance(v,ast.Constant) and "WITH w AS" in str(v.value) for v in n.values))
    return eval(compile(ast.Expression(node),"<fixture query>","eval"),{"__builtins__":{}},{"h":h})

class DiagnosticSQLTests(unittest.TestCase):
    def test_batch_resume_sql(self):
        db=duckdb.connect()
        with tempfile.TemporaryDirectory() as tmp:
            ep=str(Path(tmp)/"events.parquet");mp=str(Path(tmp)/"market.parquet")
            db.execute("CREATE TABLE events(ts_code VARCHAR,trade_date DATE,suspend_type VARCHAR)")
            db.execute("INSERT INTO events VALUES ('000088.SZ','2020-08-19','R'),('601015.SH','2020-08-19','R'),('601015.SH','2020-08-19','S'),('000717.SZ','2020-08-19',NULL)")
            db.execute('''CREATE TABLE market(ts_code VARCHAR,trade_date DATE,vol DOUBLE,ohlcv_valid BOOLEAN,limits_valid BOOLEAN,suspend_event_count INTEGER,"close" DOUBLE,adj_factor DOUBLE,factor_valid BOOLEAN)''')
            db.execute("INSERT INTO market VALUES ('000088.SZ','2020-08-19',100,true,true,1,9.07,8.0164,true),('601015.SH','2020-08-19',100,true,true,2,7.89,2.4063,true)")
            db.execute("COPY events TO ? (FORMAT PARQUET)",[ep]);db.execute("COPY market TO ? (FORMAT PARQUET)",[mp])
            name="audit-bt05-batch-actions.py"
            rows=db.execute(find(name,'SELECT ts_code,trade_date,"close"'),[mp,["000088.SZ"]]).fetchall()
            self.assertEqual(len(rows),1)
            rows=db.execute(find(name,"SELECT ts_code,trade_date,\n                count"),[ep,["000088.SZ"]]).fetchall()
            self.assertEqual(rows[0][2:],(0,1,0))
            row=db.execute(find(name,"WITH e AS"),[ep,mp,r"(600|601|603|605)[0-9]{3}[.]SH|(000|001|002|003)[0-9]{3}[.]SZ"]).fetchone()
            self.assertEqual(row,(2,1,1,1))
        db.close()

    def test_same_day_baskets_all_horizons(self):
        db=duckdb.connect()
        db.execute("CREATE TABLE signals(strategy VARCHAR,day DATE,code VARCHAR,score DOUBLE)")
        db.execute("CREATE TABLE calendar(d DATE,ix INTEGER)")
        db.execute("CREATE TABLE bars(code VARCHAR,ix INTEGER,price DOUBLE,factor DOUBLE,buyok BOOLEAN,sellok BOOLEAN)")
        d=date(2022,1,1)
        db.executemany("INSERT INTO calendar VALUES (?,?)",[(d+timedelta(days=i),i) for i in range(23)])
        for i in range(10):
            code=f"600{i:03d}.SH"
            db.execute("INSERT INTO signals VALUES ('TEST',?,?,?)",[d,code,10-i])
            db.executemany("INSERT INTO bars VALUES (?,?,?,?,?,?)",[(code,j,100. if j<=1 else 100.+i,1.,True,True) for j in range(23)])
        name="audit-bt05-i8-paired-rank.py"
        db.execute(find(name,"CREATE TEMP TABLE ranked"))
        for h in (5,10,20):
            rows=db.execute(horizon_sql(name,h)).fetchall()
            self.assertEqual(len(rows),2)
            for row in rows:
                self.assertEqual(row[2:4],(1,1))
                self.assertAlmostEqual(row[4],.02)
                self.assertAlmostEqual(row[5],.07)
                self.assertAlmostEqual(row[6],.05)
                self.assertEqual(row[8:11],(1,5,5))
        db.execute("UPDATE bars SET sellok=false WHERE code='600000.SH' AND ix=6")
        rows=db.execute(horizon_sql(name,5)).fetchall()
        self.assertTrue(all(r[3]==0 and r[4] is None for r in rows))
        db.close()

    def test_resume_timing_sql(self):
        tree=ast.parse((ROOT/"ops/research/audit-bt05-resume-timing.py").read_text())
        node=next(n for n in ast.walk(tree) if isinstance(n,ast.JoinedStr) and
              any(isinstance(v,ast.Constant) and "WITH e AS" in str(v.value) for v in n.values))
        db=duckdb.connect()
        with tempfile.TemporaryDirectory() as tmp:
            ep=str(Path(tmp)/"events.parquet");mp=str(Path(tmp)/"market.parquet")
            db.execute("CREATE TABLE events(ts_code VARCHAR,trade_date DATE,suspend_type VARCHAR,suspend_timing VARCHAR)")
            db.execute("INSERT INTO events VALUES ('000088.SZ','2020-08-19','R','09:30'),('601015.SH','2020-08-19','R',NULL),('601015.SH','2020-08-19','S',NULL)")
            db.execute("CREATE TABLE market(ts_code VARCHAR,trade_date DATE,vol DOUBLE,ohlcv_valid BOOLEAN,limits_valid BOOLEAN,suspend_event_count INTEGER)")
            db.execute("INSERT INTO market VALUES ('000088.SZ','2020-08-19',100,true,true,1),('601015.SH','2020-08-19',100,true,true,2)")
            db.execute("COPY events TO ? (FORMAT PARQUET)",[ep]);db.execute("COPY market TO ? (FORMAT PARQUET)",[mp])
            for timing in ("CAST(suspend_timing AS VARCHAR)","CAST(NULL AS VARCHAR)"):
                q=eval(compile(ast.Expression(node),"<fixture query>","eval"),{"__builtins__":{}},{"timing":timing})
                rows=db.execute(q,[ep,mp,r"(600|601|603|605)[0-9]{3}[.]SH|(000|001|002|003)[0-9]{3}[.]SZ"]).fetchall()
                self.assertEqual(len(rows),1)
                self.assertEqual(rows[0][0],"000088.SZ")
                self.assertEqual(rows[0][3],"09:30" if "suspend_timing" in timing else None)
        db.close()

    def test_regime_baskets(self):
        db=duckdb.connect()
        db.execute("CREATE TABLE signals(strategy VARCHAR,day DATE,code VARCHAR,score DOUBLE)")
        db.execute("CREATE TABLE calendar(d DATE,ix INTEGER)")
        db.execute("CREATE TABLE regimes(ix INTEGER,state VARCHAR)")
        db.execute("CREATE TABLE bars(code VARCHAR,ix INTEGER,price DOUBLE,factor DOUBLE,buyok BOOLEAN,sellok BOOLEAN)")
        d=date(2022,1,1)
        db.executemany("INSERT INTO calendar VALUES (?,?)",[(d+timedelta(days=i),i) for i in range(23)])
        db.execute("INSERT INTO regimes VALUES (0,'BEAR')")
        for i in range(10):
            code=f"600{i:03d}.SH"
            db.execute("INSERT INTO signals VALUES ('oversold_reversion_v0',?,?,?)",[d,code,10-i])
            db.executemany("INSERT INTO bars VALUES (?,?,?,?,?,?)",[(code,j,100. if j<=1 else 100.+i,1.,True,True) for j in range(23)])
        name="audit-bt05-i8-market-regime.py"
        db.execute(find(name,"CREATE TEMP TABLE ranked"))
        for h in (5,10,20):
            rows=db.execute(horizon_sql(name,h)).fetchall()
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0][:5],("DEVELOPMENT","BEAR","TEN_OR_MORE",1,1))
            self.assertAlmostEqual(rows[0][5],.02)
            self.assertEqual(rows[0][8:10],(5,5))
        db.execute("UPDATE bars SET sellok=false WHERE code='600000.SH' AND ix=6")
        row=db.execute(horizon_sql(name,5)).fetchone()
        self.assertEqual(row[4],0)
        self.assertIsNone(row[5])
        db.close()

    def test_delayed_signal_sql_month_boundary(self):
        tree=ast.parse((ROOT/"backend/value_screener/bt05_research.py").read_text())
        queries=[n.value for n in ast.walk(tree) if isinstance(n,ast.Constant) and isinstance(n.value,str)]
        create=next(q for q in queries if q.startswith("CREATE TEMP TABLE delay_calendar"))
        shift=next(q for q in queries if q.startswith("CREATE TEMP TABLE delayed_signals"))
        db=duckdb.connect()
        ds=[date(2024,1,31),date(2024,2,1),date(2024,2,2)]
        db.execute("CREATE TABLE signals(strategy VARCHAR,day DATE,code VARCHAR,score DOUBLE)")
        db.execute("INSERT INTO signals VALUES ('S',?,'A',2.),('S',?,'B',1.),('S',?,'C',9.)",[ds[0],ds[0],ds[2]])
        db.execute(create,[ds[:-1],ds[1:]])
        db.execute(shift)
        self.assertEqual(db.execute("SELECT day,code,score FROM delayed_signals ORDER BY day,score DESC").fetchall(),[(ds[1],"A",2.),(ds[1],"B",1.)])
        db.close()

if __name__=="__main__":unittest.main()
