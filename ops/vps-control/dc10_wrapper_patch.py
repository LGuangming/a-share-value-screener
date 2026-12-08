"""DC10-B6: exact-match patch for the reviewed installed deployment wrapper.

Only generate a candidate; never write to the live wrapper or run a deployment.
The operator must install the reviewed modules under dc10/ and initialize the
journal before activating the candidate.
"""
import ast
import difflib
import hashlib
from pathlib import Path
import sys

INSTALLED_SHA = "8ce2a5c9c9ca871030d80b6965360ed9bbaad05fb87c6d2c72c89606615527e5"
OLD_RUN = '''        run(["/usr/bin/python3",str(UPDATER),"apply","600000.SH","2025"],
            env={**ENV,"ASHARE_DEPLOY_CONFIRM":"APPLY-VERIFIED-PRODUCTION-PAIR"})'''
NEW_RUN = '''        try:
            applied = run(["/usr/bin/python3",str(UPDATER),"apply","600000.SH","2025"],
                capture=True,env={**ENV,"ASHARE_DEPLOY_CONFIRM":"APPLY-VERIFIED-PRODUCTION-PAIR"})
        except subprocess.CalledProcessError as exc:
            if exc.stdout: print(exc.stdout,end="",flush=True)
            raise
        if applied.stdout: print(applied.stdout,end="",flush=True)'''
OLD_HEALTH = '''        if state!="healthy" or not current: raise ValueError("production health not verified")
        if current!=rev:'''
NEW_HEALTH = '''        if state!="healthy" or not current: raise ValueError("production health not verified")
        # DC10: registration is advisory; never turn a successful deployment into a failure.
        try:
            root = Path(__file__).resolve().parent / "dc10"
            for name in ("deployment_history.py","deployment_history_store.py",
                         "deployment_history_integration.py","docker-image-gc.py"):
                trusted(root/name)
            sys.path.insert(0,str(root))
            try:
                from deployment_history_integration import record_after_apply
                status = record_after_apply(applied.stdout,applied.returncode)
                print("DC10_JOURNAL:",status,flush=True)
            finally:
                sys.path.remove(str(root))
        except Exception:
            print("DC10_JOURNAL_GAP: registration failed; deletion remains prohibited",flush=True)
        if current!=rev:'''


def patch_source(source):
    tree = ast.parse(source)
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef)
             and node.name == "deploy"]
    if len(nodes) != 1:
        raise ValueError("deployment function missing or ambiguous")
    deploy = ast.get_source_segment(source, nodes[0])
    for anchor in (OLD_RUN, OLD_HEALTH):
        if deploy.count(anchor) != 1 or source.count(anchor) != 1:
            raise ValueError("reviewed deployment anchor missing or ambiguous")
    result = source.replace(OLD_RUN, NEW_RUN, 1).replace(OLD_HEALTH, NEW_HEALTH, 1)
    compile(result, "<dc10-candidate>", "exec")
    return result


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: dc10_wrapper_patch.py INPUT CANDIDATE")
    path, output = map(Path, sys.argv[1:])
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != INSTALLED_SHA:
        raise SystemExit("BLOCK: installed wrapper has changed")
    candidate = patch_source(data.decode("utf-8"))
    with output.open("x") as f:
        f.write(candidate)
    print("".join(difflib.unified_diff(data.decode().splitlines(True),
                                     candidate.splitlines(True),
                                     fromfile="reviewed", tofile="candidate")))
    print("DC10_WRAPPER_CANDIDATE: PASS")


if __name__ == "__main__":
    main()
