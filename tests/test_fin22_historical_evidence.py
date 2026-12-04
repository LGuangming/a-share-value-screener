import unittest
from datetime import date
import duckdb
from scripts.fin22_historical_evidence import audit, classify, version_breakdown

D = date(2025, 1, 15)


class HistoricalEvidenceTest(unittest.TestCase):
    def status(self, **changes):
        row = dict(n=1, candidate="20241030", flags="[]", comp_type="1",
                   end_type="1", calendar_n=1, actual="20241030",
                   lineage_n=1, source_n=1, cutoff=D)
        row.update(changes)
        return classify(**row)

    def test_conservative_statuses(self):
        self.assertEqual(self.status(), "dated_candidate_not_pit_certified")
        for changes, expected in [
            (dict(n=2), "multiple_payloads_review"),
            (dict(lineage_n=0), "missing_lineage"),
            (dict(flags='["updated_version_lineage_unverified"]'), "revision_lineage_unverified"),
            (dict(end_type=""), "unknown_statement_type"),
            (dict(candidate=""), "invalid_version_date"),
            (dict(candidate="20250115"), "not_available_prior_day"),
            (dict(candidate="20250116"), "not_available_prior_day"),
            (dict(calendar_n=0), "missing_calendar"),
            (dict(calendar_n=2), "conflicting_calendar"),
            (dict(actual="20241029"), "calendar_date_mismatch"),
            (dict(flags='["missing_core"]'), "missing_core"),
        ]:
            with self.subTest(changes=changes):
                self.assertEqual(self.status(**changes), expected)

    def test_observed_groups_and_duplicates(self):
        with duckdb.connect(":memory:") as c:
            c.execute("CREATE TABLE versions(id BIGINT,api VARCHAR,code VARCHAR,period VARCHAR,report_type VARCHAR,comp_type VARCHAR,end_type VARCHAR,candidate_date VARCHAR,flags VARCHAR)")
            c.execute("CREATE TABLE lineage(version_id BIGINT,source_id BIGINT)")
            c.execute("CREATE TABLE sources(id BIGINT,api VARCHAR)")
            c.execute("CREATE TABLE calendar(code VARCHAR,period VARCHAR,actual_date VARCHAR)")
            c.execute("""INSERT INTO versions VALUES
              (1,'income','600001.SH','20240930','1','1','1','20241030','[]'),
              (2,'income','600002.SH','20240930','1','1','1','20241030','[]'),
              (3,'income','600002.SH','20240930','1','1','1','20250116','[]'),
              (4,'income','300001.SZ','20240930','1','1','1','20241030','[]'),
              (5,'income','600003.SH','20240930','2','1','1','20241030','[]'),
              (6,'cashflow','600001.SH','20240930','1','1','1','20241030','[]')""")
            c.execute("INSERT INTO sources VALUES (1,'income'),(2,'cashflow')")
            c.execute("INSERT INTO lineage VALUES (1,1),(1,1),(2,1),(3,1),(6,2)")
            c.execute("""INSERT INTO calendar VALUES
              ('600001.SH','20240930','20241030'),
              ('600002.SH','20240930','20241030')""")
            result = audit(c, date(2024,9,30), date(2024,9,30), D)
            self.assertEqual(result["observed_groups"], 3)
            self.assertEqual(result["observed_payloads"], 4)
            self.assertEqual(result["status_counts"], {
                "dated_candidate_not_pit_certified": 2,
                "multiple_payloads_review": 1})
            self.assertFalse(result["missing_group_coverage_certified"])
            with self.assertRaises(ValueError):
                audit(c, date(2020,1,1), date(2024,9,30), D)


    def test_version_breakdown_reconciles_and_never_selects(self):
        with duckdb.connect(":memory:") as c:
            c.execute("CREATE TABLE versions(api VARCHAR,code VARCHAR,period VARCHAR,report_type VARCHAR,comp_type VARCHAR,end_type VARCHAR,candidate_date VARCHAR,flags VARCHAR)")
            c.execute("""INSERT INTO versions VALUES
              ('income','600001.SH','20240930','1','1','1','20241030','[]'),
              ('income','600001.SH','20240930','1','1','1','20241030','[]'),
              ('income','600001.SH','20240930','1','1','','20241030','[]'),
              ('income','600001.SH','20240930','1','1','1','20250115','[]'),
              ('income','600002.SH','20240930','1','1','1','20241030','["updated_version_lineage_unverified"]')""")
            c.execute("CREATE TABLE group_quality AS SELECT api,code,period,report_type,comp_type,end_type,candidate_date,count(*) versions,CASE WHEN count(*)=2 THEN 'metadata_only' ELSE 'single_distinct_payload' END classification FROM versions GROUP BY ALL")
            r=version_breakdown(c,date(2024,9,30),date(2024,9,30),D,2,5)
            self.assertEqual(r["totals"]["exact_groups"],4)
            self.assertEqual(r["totals"]["on_or_after_signal_exact_groups"],1)
            self.assertEqual(r["prior_day_exact_group_classifications"]["metadata_only"],1)
            flags=r["statement_group_flags_nonexclusive"]
            self.assertEqual(flags["latest_prior_legacy_overlap_review"],1)
            self.assertEqual(flags["latest_prior_revision_flag_present"],1)
            self.assertFalse(r["causal_selection_performed"])
            c.execute("UPDATE group_quality SET versions=999 WHERE classification='metadata_only'")
            with self.assertRaises(ValueError):
                version_breakdown(c,date(2024,9,30),date(2024,9,30),D,2,5)

if __name__ == "__main__":
    unittest.main()
