#!/usr/bin/env python3
"""Owner-selected immutable-source research jobs; independent from production bridge lanes."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
import urllib.request
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge

TITLE = "ASHARE RESEARCH v1"
SCHEMA = "ashare-research-job-v1"
RESULT_SCHEMA = "ashare-research-result-v1"
SOURCE_REPO = "LGuangming/a-share-value-screener"
SOURCE_ID = 1468368990
SHA = re.compile(r"[0-9a-f]{40}\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
ENTRY = re.compile(r"ops/research/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.py\Z")
KEY = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")
STATUS = re.compile(r"[A-Z0-9_]{1,80}\Z")
SPOOL = Path("/var/lib/ashare-generic-research-spool")
STATE = Path("/var/lib/ashare-generic-research-bridge")
WORK = Path("/var/lib/ashare-generic-research-work")
INPUT = Path("/var/lib/ashare-research-work")
PYTHON = Path("/opt/ashare-research-runtime/bin/python")
MAX_ARCHIVE = 16 * 1024**2
MAX_EXPANDED = 128 * 1024**2
MAX_FILES = 10000
MAX_REPORT = 36 * 1024
TERMINAL = {"completed", "failed", "timeout", "rejected", "interrupted_unknown_do_not_retry"}

def require(ok, message):
    if not ok:
        raise ValueError(message)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def hashdoc(data):
    return digest(bridge.dump(data).encode())

def validate(doc):
    require(isinstance(doc, dict) and set(doc) == {
        "schema", "task", "revision", "entrypoint", "timeout_seconds", "args"
    }, "invalid research request fields")
    require(doc["schema"] == SCHEMA and doc["task"] == "run", "invalid research request")
    require(isinstance(doc["revision"], str) and SHA.fullmatch(doc["revision"]), "exact commit required")
    require(isinstance(doc["entrypoint"], str) and ENTRY.fullmatch(doc["entrypoint"]), "invalid entrypoint")
    require(type(doc["timeout_seconds"]) is int and 1 <= doc["timeout_seconds"] <= 7200, "timeout limit")
    args = doc["args"]
    require(isinstance(args, list) and len(args) <= 12 and all(
        isinstance(a, str) and len(a) <= 160 and all(32 <= ord(c) <= 126 for c in a)
        for a in args), "invalid arguments")
    return doc

def parse_issue(issue, actors, now):
    if (issue.get("title") != TITLE or issue.get("state") != "open" or "pull_request" in issue
            or issue.get("user", {}).get("id") not in actors
            or issue.get("user", {}).get("type") != "User"):
        return None
    try:
        n, iid = issue["number"], issue["id"]
        require(type(n) is int and n > 0 and type(iid) is int and 0 < iid < 10**30, "issue identity")
        created = datetime.fromisoformat(issue["created_at"].replace("Z", "+00:00"))
        require(0 <= (now-created).total_seconds() <= 900, "expired request")
        body = issue["body"]
        require(isinstance(body, str) and len(body) <= 3000, "request size")
        doc = bridge.strict_json(body)
        if doc != {"schema":SCHEMA,"task":"capabilities"}:
            validate(doc)
        return n, iid, doc, hashdoc(doc)
    except (ValueError, TypeError, KeyError, AttributeError):
        return None

def atomic(path, data, mode=0o600):
    require(not path.is_symlink(), "symlink output")
    tmp = path.with_name(path.name + ".tmp")
    if tmp.exists() or tmp.is_symlink():
        tmp.unlink()
    with tmp.open("xb") as f:
        os.fchmod(f.fileno(), mode)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

def write_json(path, doc, mode=0o600):
    atomic(path, bridge.dump(doc).encode(), mode)

def read_bounded(path, limit):
    fd = bridge.open_local(path)
    try:
        with os.fdopen(fd, "rb") as f:
            fd = -1
            data = f.read(limit + 1)
        require(len(data) <= limit, "oversized input")
        return data
    finally:
        if fd >= 0:
            os.close(fd)

def read_json(path, limit=MAX_REPORT + 8192):
    return bridge.strict_json(read_bounded(path, limit).decode())

def public_get(url, limit):
    # No control-repository token, redirects or proxy credentials are used.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), bridge.NoRedirect())
    request = urllib.request.Request(url, headers={"User-Agent": "ashare-research-gateway-v1"})
    with opener.open(request, timeout=40) as response:
        data = response.read(limit + 1)
    require(len(data) <= limit, "source download exceeds limit")
    return data

def fetch_source(revision):
    require(SHA.fullmatch(revision), "invalid revision")
    api = "https://api.github.com/repos/" + SOURCE_REPO
    info = bridge.strict_json(public_get(api, 200000).decode())
    require(info.get("id") == SOURCE_ID and info.get("private") is False, "source repository identity")
    commit = bridge.strict_json(public_get(api + "/git/commits/" + revision, 500000).decode())
    require(commit.get("sha") == revision, "source commit identity")
    return public_get("https://codeload.github.com/" + SOURCE_REPO + "/zip/" + revision, MAX_ARCHIVE)

def archive_members(data, revision, entrypoint):
    """Validate the entire archive before writing any files."""
    require(len(data) <= MAX_ARCHIVE, "archive size")
    prefix = SOURCE_REPO.split("/")[-1] + "-" + revision
    archive = zipfile.ZipFile(io.BytesIO(data))
    members = []
    seen = set()
    total = 0
    try:
        require(len(archive.infolist()) <= MAX_FILES, "too many files")
        for item in archive.infolist():
            name = item.filename
            require("\\" not in name and not name.startswith("/") and
                    all(ord(c) >= 32 for c in name), "invalid archive path")
            parts = name.rstrip("/").split("/")
            require(parts[0] == prefix and all(p not in ("", ".", "..", ".git") for p in parts),
                    "unsafe archive path")
            rel = PurePosixPath(*parts[1:])
            mode = (item.external_attr >> 16) & 0xffff
            kind = stat.S_IFMT(mode)
            require(kind in (0, stat.S_IFDIR if item.is_dir() else stat.S_IFREG), "nonregular archive member")
            if len(parts) == 1:
                require(item.is_dir(), "archive root")
                continue
            require(rel not in seen, "duplicate archive path")
            seen.add(rel)
            total += item.file_size
            require(total <= MAX_EXPANDED, "expanded archive limit")
            members.append((item, rel))
        require(any(str(rel) == entrypoint and not item.is_dir() for item, rel in members),
                "entrypoint absent in pinned source")
        return archive, members
    except BaseException:
        archive.close()
        raise

def extract_source(data, revision, entrypoint, dest):
    archive, members = archive_members(data, revision, entrypoint)
    try:
        dest.mkdir(mode=0o700)
        for item, rel in members:
            path = dest.joinpath(*rel.parts)
            if item.is_dir():
                path.mkdir(mode=0o700, parents=True, exist_ok=True)
            else:
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with archive.open(item) as source, path.open("xb") as target:
                    shutil.copyfileobj(source, target, length=65536)
                require(path.stat().st_size == item.file_size, "archive length mismatch")
    finally:
        archive.close()

def clean_report(doc):
    count = 0
    def walk(value, depth):
        nonlocal count
        count += 1
        require(count <= 1500 and depth <= 6, "report complexity")
        if value is None or type(value) is bool:
            return value
        if type(value) in (int, float):
            require(math.isfinite(value) and abs(value) <= 1e18, "report numeric value")
            return value
        if isinstance(value, str):
            require(STATUS.fullmatch(value) or DIGEST.fullmatch(value), "report text not permitted")
            return value
        require(isinstance(value, dict) and len(value) <= 128, "only structured metrics permitted")
        require(all(isinstance(k, str) and KEY.fullmatch(k) for k in value), "report key")
        return {k: walk(v, depth+1) for k, v in value.items()}
    require(isinstance(doc, dict), "report must be an object")
    result = walk(doc, 0)
    require(result.get("formal_backtest_ready") is not True, "research cannot certify results")
    require(len(bridge.dump(result).encode()) <= MAX_REPORT, "report size")
    return result

def request_path(iid):
    return SPOOL / "requests" / f"issue-{iid}.json"

def archive_path(iid):
    return SPOOL / "requests" / f"issue-{iid}.zip"

def result_path(iid):
    return SPOOL / "results" / f"issue-{iid}.json"

def publish(job):
    path = request_path(job["issue_id"])
    if path.exists():
        require(read_json(path) == job, "queue identity changed")
    else:
        require(digest(read_bounded(archive_path(job["issue_id"]), MAX_ARCHIVE)) ==
                job["archive_sha256"], "staged archive changed")
        write_json(path, job, 0o640)

def validate_job(job, repository_id):
    require(isinstance(job, dict) and set(job) == {
        "repository_id", "issue_id", "issue_number", "request", "request_sha256", "archive_sha256"
    }, "job schema")
    require(job["repository_id"] == repository_id, "queue repository identity")
    for k in ("issue_id", "issue_number"):
        require(type(job[k]) is int and job[k] > 0, "queue issue identity")
    validate(job["request"])
    require(hashdoc(job["request"]) == job["request_sha256"], "request identity")
    require(isinstance(job["archive_sha256"], str) and DIGEST.fullmatch(job["archive_sha256"]), "archive hash")
    return job

def identity(job):
    return {k:job[k] for k in ("repository_id","issue_id","request_sha256","archive_sha256")}

def clean_receipt(job, result):
    require(isinstance(result, dict) and all(result.get(k) == v for k,v in identity(job).items()),
            "result identity")
    require(result.get("schema") == RESULT_SCHEMA, "result schema")
    status = result.get("status")
    require(status in TERMINAL | {"running"}, "result status")
    out = {"schema":RESULT_SCHEMA, **identity(job), "status":status,
           "revision":job["request"]["revision"], "formal_backtest_ready":False}
    for key in ("elapsed_seconds", "exit_code"):
        if key in result:
            val = result[key]
            require(type(val) in (int,float) and math.isfinite(val), "result number")
            out[key] = val
    if result.get("reason") in ("source_fetch_failed","invalid_archive","execution_failed","report_invalid",
                                "worker_interrupted","local_execution_error"):
        out["reason"] = result["reason"]
    if status == "completed":
        out["report"] = clean_report(result["report"])
    return out

def deliver(gh, job, receipt, state_path):
    gh.verify_repo(job["repository_id"])
    body = "ASHARE RESEARCH RESULT v1\n\n" + bridge.dump(receipt)
    n = job["issue_number"]
    comments = gh.call(f"/issues/{n}/comments?per_page=100")
    if not any(c.get("body") == body for c in comments):
        gh.call(f"/issues/{n}/comments", "POST", {"body":body})
    gh.close(n)
    write_json(state_path, {"job":job,"phase":"closed"})

def dispatch(cfg, gh, now, fetcher=fetch_source):
    gh.verify_repo(cfg["repository_id"])
    with (STATE / "bridge.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pending = 0
        for p in sorted(STATE.glob("issue-*.json")):
            state = read_json(p)
            job = validate_job(state["job"], cfg["repository_id"])
            if state["phase"] == "closed":
                continue
            require(state["phase"] == "queued", "unknown dispatch phase")
            publish(job)
            if result_path(job["issue_id"]).exists():
                receipt = clean_receipt(job, read_json(result_path(job["issue_id"])))
                if receipt["status"] in TERMINAL:
                    deliver(gh, job, receipt, p)
                    return
            pending += 1
        for issue in gh.issues():
            req = parse_issue(issue, set(cfg["actor_ids"]), now)
            if req is None:
                continue
            n, iid, doc, h = req
            p = STATE / f"issue-{iid}.json"
            if p.exists() or (pending >= 4 and doc["task"] == "run"):
                continue
            if parse_issue(gh.call(f"/issues/{n}"), set(cfg["actor_ids"]), now) != req:
                continue
            if doc["task"] == "capabilities":
                receipt = {"schema":RESULT_SCHEMA,"issue_id":iid,"request_sha256":h,
                           "status":"completed","generic_research":True,
                           "fixed_task_whitelist":False,"entrypoint_prefix":"ops/research/",
                           "timeout_max_seconds":7200,"max_pending_jobs":4,
                           "network_in_worker":False,"formal_backtest_ready":False}
                gh.call(f"/issues/{n}/comments","POST",{"body":"ASHARE RESEARCH RESULT v1\n\n"+bridge.dump(receipt)})
                gh.close(n)
                return
            # A rejected source request does not produce executable spool entries.
            try:
                data = fetcher(doc["revision"])
                archive, _ = archive_members(data, doc["revision"], doc["entrypoint"])
                archive.close()
            except Exception:
                receipt = {"schema":RESULT_SCHEMA,"issue_id":iid,"request_sha256":h,
                           "status":"rejected","reason":"source_fetch_failed","formal_backtest_ready":False}
                gh.call(f"/issues/{n}/comments","POST",{"body":"ASHARE RESEARCH RESULT v1\n\n"+bridge.dump(receipt)})
                gh.close(n)
                return
            job = {"repository_id":cfg["repository_id"],"issue_id":iid,"issue_number":n,
                   "request":doc,"request_sha256":h,"archive_sha256":digest(data)}
            atomic(archive_path(iid), data, 0o640)
            write_json(p, {"job":job,"phase":"queued"})
            publish(job)
            return

def execute(job):
    doc = job["request"]
    started = time.monotonic()
    folder = WORK / f"issue-{job['issue_id']}"
    folder.mkdir(mode=0o700)
    source = folder / "source"
    output = folder / "output"
    output.mkdir(mode=0o700)
    data = read_bounded(archive_path(job["issue_id"]), MAX_ARCHIVE)
    require(digest(data) == job["archive_sha256"], "archive content changed")
    extract_source(data, doc["revision"], doc["entrypoint"], source)
    env = {"PATH":"/usr/bin:/bin", "LANG":"C.UTF-8",
           "HOME":str(folder), "ASHARE_JOB_OUTPUT":str(output),
           "ASHARE_RESEARCH_INPUT":str(INPUT), "ASHARE_SOURCE_ROOT":str(source),
           "ASHARE_SOURCE_REVISION":doc["revision"]}
    log = folder / "run.log"
    # Locally retained output only; never upload raw logs or arbitrary files.
    with log.open("xb") as f:
        proc = subprocess.Popen([str(PYTHON), "-I", "-B", str(source/doc["entrypoint"]), *doc["args"]],
                                cwd=output, env=env, stdin=subprocess.DEVNULL,
                                stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = proc.wait(timeout=doc["timeout_seconds"])
            result = {"status":"completed" if code == 0 else "failed","exit_code":code}
        except subprocess.TimeoutExpired:
            result = {"status":"timeout"}
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    result["elapsed_seconds"] = round(time.monotonic()-started, 3)
    if result["status"] == "completed":
        try:
            result["report"] = clean_report(read_json(output/"report.json", MAX_REPORT))
        except Exception:
            result.update(status="failed", reason="report_invalid")
    return result

def worker(repository_id, executor=execute):
    with (SPOOL/"results"/"worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for p in sorted((SPOOL/"requests").glob("issue-*.json")):
            job = validate_job(read_json(p), repository_id)
            iid = job["issue_id"]
            require(p == request_path(iid), "queue filename")
            dest = result_path(iid)
            base = {"schema":RESULT_SCHEMA, **identity(job)}
            if dest.exists():
                old = clean_receipt(job, read_json(dest))
                if old["status"] == "running":
                    write_json(dest, {**base,"status":"interrupted_unknown_do_not_retry",
                                      "reason":"worker_interrupted"}, 0o640)
                    return
                continue
            write_json(dest, {**base,"status":"running"}, 0o640)
            try:
                result = executor(job)
            except Exception:
                result = {"status":"failed","reason":"local_execution_error"}
            clean_receipt(job, {**base, **result})
            write_json(dest, {**base, **result}, 0o640)
            return

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("dispatch","worker"))
    p.add_argument("--credential", type=Path)
    p.add_argument("--config", type=Path, default=Path("/etc/ashare-control/config.json"))
    a = p.parse_args()
    if os.geteuid() == 0:
        p.error("refuse root")
    os.umask(0o077)
    try:
        if a.mode == "dispatch":
            cfg = bridge.config(a.config)
            require(a.credential is not None, "missing control credential")
            gh = bridge.GitHub(a.credential.read_text().strip(), cfg["repository"])
            dispatch(cfg, gh, datetime.now(timezone.utc))
        else:
            require(a.credential is None, "worker must not receive credentials")
            # This root-owned file contains only the private repository numeric ID.
            cfg = bridge.strict_json(bridge.trusted_file(a.config).read_text())
            require(set(cfg) == {"repository_id"} and type(cfg["repository_id"]) is int, "worker config")
            worker(cfg["repository_id"])
    except Exception:
        print("GENERIC_RESEARCH_FAILED: inspect local service journal", file=sys.stderr)
        raise SystemExit(1)

if __name__ == "__main__":
    main()
