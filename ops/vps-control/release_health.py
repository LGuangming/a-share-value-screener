"""Root dispatcher invokes a fixed, nonprivileged systemd transient health unit."""
import subprocess
import pwd
from pathlib import Path
from release_pointer import trusted_dir

PYTHON="/opt/ashare-research-runtime/bin/python"
def health_check(dest):
    dest=trusted_dir(dest)
    user=pwd.getpwnam("ashare-research")
    if user.pw_uid==0 or user.pw_gid==0:
        raise ValueError("Invalid research identity")
    backend=trusted_dir(dest/"backend")
    cmd=["/usr/bin/systemd-run","--quiet","--wait","--collect",
         "--property=User=ashare-research",
         "--property=Group="+str(user.pw_gid),
         "--property=NoNewPrivileges=yes",
         "--property=ProtectSystem=strict",
         "--property=ProtectHome=yes",
         "--property=PrivateTmp=yes",
         "--property=PrivateNetwork=yes",
         "--property=PrivateDevices=yes",
         "--property=CapabilityBoundingSet=",
         "--property=RestrictSUIDSGID=yes",
         "--property=RuntimeMaxSec=60",
         "--property=MemoryMax=512M",
         "--property=TasksMax=32",
         "--property=StandardOutput=null",
         "--property=StandardError=null",
         "--property=WorkingDirectory="+str(backend),
         "--setenv=PYTHONDONTWRITEBYTECODE=1",
         PYTHON,"-I","-B","-c",
         "import sys; sys.path.insert(0,sys.argv[1]); import value_screener.bt05_dividend_reconcile",
         str(backend)]
    return subprocess.run(cmd,env={"PATH":"/usr/bin:/bin","LANG":"C"},
                          stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL,timeout=90).returncode==0
