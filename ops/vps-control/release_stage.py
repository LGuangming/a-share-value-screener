"""Stage an already verified complete release manifest; dispatcher lock required."""
import hashlib
import os
import shutil
import tempfile
from pathlib import Path, PurePosixPath
from release_policy import SHA
from release_pointer import trusted_dir

def stage(root, revision, files, manifest):
    root=trusted_dir(root)
    versions=trusted_dir(root/"versions")
    if not isinstance(revision,str) or not SHA.fullmatch(revision):
        raise ValueError("Invalid revision")
    if not files or set(files)!=set(manifest):
        raise ValueError("Incomplete manifest")
    dest=versions/revision
    if os.path.lexists(dest):
        raise ValueError("Release already exists")
    tmp=Path(tempfile.mkdtemp(prefix=".stage-",dir=versions))
    try:
        total=0
        for name, data in sorted(files.items()):
            p=PurePosixPath(name)
            if (p.is_absolute() or str(p)!=name or ".." in p.parts
                or len(p.parts)<2 or p.parts[0]!="backend"
                or p.suffix!=".py" or not isinstance(data,bytes)):
                raise ValueError("Invalid release payload")
            total+=len(data)
            if total>64*1024*1024 or hashlib.sha256(data).hexdigest()!=manifest[name]:
                raise ValueError("Payload limit or digest mismatch")
            out=tmp.joinpath(*p.parts)
            out.parent.mkdir(parents=True,exist_ok=True)
            with out.open("xb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            out.chmod(0o444)
        for directory, _, _ in os.walk(tmp,topdown=False):
            os.chmod(directory,0o555)
            fd=os.open(directory,os.O_DIRECTORY|os.O_RDONLY)
            try: os.fsync(fd)
            finally: os.close(fd)
        os.rename(tmp,dest)
        fd=os.open(versions,os.O_DIRECTORY|os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)
        return dest
    finally:
        if tmp.exists():
            for directory, _, _ in os.walk(tmp):
                os.chmod(directory,0o700)
            shutil.rmtree(tmp)
