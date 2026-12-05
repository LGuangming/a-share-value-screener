#!/usr/bin/env python3
"""Synthetic gateway acceptance; no VPS credentials or live network required."""
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import generic_research as g

REV = "a"*40
PREFIX = "a-share-value-screener-"+REV
ENTRY = "ops/research/new_unregistered_task.py"
REQUEST = {"schema":g.SCHEMA,"task":"run","revision":REV,"entrypoint":ENTRY,
           "args":[],"timeout_seconds":60}

def archive(extra=None, script=None):
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,"w") as z:
        z.writestr(PREFIX+"/"+ENTRY,script or "pass\n")
        if extra:
            extra(z)
    return stream.getvalue()

def issue(now, doc=None, actor=10):
    return {"title":g.TITLE,"state":"open","user":{"id":actor,"type":"User"},
            "number":7,"id":20,"created_at":now.isoformat(),
            "body":json.dumps(doc or REQUEST)}

class FakeGitHub:
    def __init__(self,i):
        self.i=i
        self.comments=[]
    def verify_repo(self,expected):
        assert expected==99
    def issues(self):
        return [self.i] if self.i["state"]=="open" else []
    def call(self,path,method="GET",body=None):
        if path=="/issues/7":
            return self.i
        if path=="/issues/7/comments?per_page=100":
            return self.comments
        if path=="/issues/7/comments" and method=="POST":
            self.comments.append(body)
            return {}
        raise AssertionError(path)
    def close(self,n):
        assert n==7
        self.i["state"]="closed"

class Tests(unittest.TestCase):
    def test_new_names_without_registry(self):
        for name in ("arbitrary_new_task","i7_new","i8_future"):
            doc=dict(REQUEST,entrypoint="ops/research/"+name+".py")
            self.assertEqual(g.validate(doc),doc)
        for doc in (dict(REQUEST,revision="main"),dict(REQUEST,entrypoint="../x.py"),
                    dict(REQUEST,entrypoint="/bin/bash"),dict(REQUEST,timeout_seconds=7201),
                    dict(REQUEST,args=["\n"]),dict(REQUEST,command="echo x")):
            with self.assertRaises(ValueError):
                g.validate(doc)
    def test_owner_and_expiry(self):
        now=datetime.now(timezone.utc)
        self.assertIsNotNone(g.parse_issue(issue(now),{10},now))
        self.assertIsNone(g.parse_issue(issue(now,actor=11),{10},now))
        self.assertIsNone(g.parse_issue(issue(now-timedelta(seconds=901)),{10},now))
        cap={"schema":g.SCHEMA,"task":"capabilities"}
        self.assertEqual(g.parse_issue(issue(now,cap),{10},now)[2],cap)
    def test_archive(self):
        z,_=g.archive_members(archive(),REV,ENTRY)
        z.close()
        for name in ("../escape","foo/../../escape","/abs","foo\\evil",".git/config"):
            with self.assertRaises(ValueError):
                g.archive_members(archive(lambda z:z.writestr(PREFIX+"/"+name,"x")),REV,ENTRY)
        def link(z):
            info=zipfile.ZipInfo(PREFIX+"/link")
            info.create_system=3
            info.external_attr=(stat.S_IFLNK|0o777)<<16
            z.writestr(info,"/etc/passwd")
        with self.assertRaises(ValueError):
            g.archive_members(archive(link),REV,ENTRY)
        with self.assertRaises(ValueError):
            g.archive_members(archive(),REV,"ops/research/absent.py")
        with patch.object(g,"MAX_EXPANDED",3):
            with self.assertRaises(ValueError):
                g.archive_members(archive(),REV,ENTRY)
    def test_report(self):
        self.assertEqual(g.clean_report({"status":"RESEARCH_ONLY","value":.25}),{"status":"RESEARCH_ONLY","value":.25})
        for doc in ({"formal_backtest_ready":True},{"path":"/etc/passwd"},{"value":float("nan")},
                    {"raw":[1,2,3]},{"long":"A"*81}):
            with self.assertRaises(ValueError):
                g.clean_report(doc)
    def test_dispatch_and_execute_once(self):
        now=datetime.now(timezone.utc)
        gh=FakeGitHub(issue(now))
        script=("import json,os\nfrom pathlib import Path\n"
                "p=Path(os.environ['ASHARE_JOB_OUTPUT'])/'report.json'\n"
                "p.write_text(json.dumps({'status':'RESEARCH_ONLY','value':7}))\n")
        data=archive(script=script)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            spool=root/"spool"; state=root/"state"; work=root/"work"
            for p in (spool/"requests",spool/"results",state,work):
                p.mkdir(parents=True)
            with patch.multiple(g,SPOOL=spool,STATE=state,WORK=work,PYTHON=Path(sys.executable)):
                cfg={"repository_id":99,"actor_ids":[10]}
                g.dispatch(cfg,gh,now,lambda rev:data)
                g.dispatch(cfg,gh,now,lambda rev:self.fail("duplicate fetch"))
                g.worker(99)
                g.worker(99,lambda job:self.fail("duplicate execution"))
                g.dispatch(cfg,gh,now)
                self.assertEqual(gh.i["state"],"closed")
                self.assertEqual(len(gh.comments),1)
                receipt=json.loads(gh.comments[0]["body"].split("\n\n",1)[1])
                self.assertEqual(receipt["status"],"completed")
                self.assertEqual(receipt["report"]["value"],7)
                self.assertFalse(receipt["formal_backtest_ready"])
    def test_uncertain_job_not_replayed(self):
        now=datetime.now(timezone.utc)
        gh=FakeGitHub(issue(now))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            spool=root/"spool"; state=root/"state"
            for p in (spool/"requests",spool/"results",state):
                p.mkdir(parents=True)
            with patch.multiple(g,SPOOL=spool,STATE=state):
                cfg={"repository_id":99,"actor_ids":[10]}
                g.dispatch(cfg,gh,now,lambda rev:archive())
                job=g.read_json(g.request_path(20))
                g.write_json(g.result_path(20),{"schema":g.RESULT_SCHEMA,**g.identity(job),"status":"running"})
                g.worker(99,lambda job:self.fail("unsafe replay"))
                g.dispatch(cfg,gh,now)
                receipt=json.loads(gh.comments[0]["body"].split("\n\n",1)[1])
                self.assertEqual(receipt["status"],"interrupted_unknown_do_not_retry")

if __name__=="__main__":
    unittest.main(verbosity=2)
