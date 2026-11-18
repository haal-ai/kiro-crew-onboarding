"""Job-owned atomic control files and immutable content-addressed evidence."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def now(): return datetime.now(timezone.utc).isoformat()
def digest(data): return hashlib.sha256(data).hexdigest()
def read(path): return json.loads(Path(path).read_text())
def write(path, value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.write-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as f: json.dump(value,f,indent=2,ensure_ascii=False);f.write('\n')
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def contained(root,path):
    root=Path(root).resolve();p=(root/path).resolve()
    if not p.is_relative_to(root): raise ValueError('Path escapes owned workspace')
    return p

def capture(root, content, metadata):
    if isinstance(content,str): content=content.encode()
    sha=digest(content);path=Path(root)/'evidence/raw'/sha[:2]/sha
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        if digest(path.read_bytes())!=sha: raise ValueError('Immutable evidence was modified')
    else:
        with path.open('xb') as f: f.write(content)
        path.chmod(0o444)
    return dict(metadata,sha256=sha,local_path=str(path.relative_to(root)),retrieved_at=now(),bytes=len(content))

def command(argv,cwd=None,timeout=90):
    env=dict(os.environ,GIT_TERMINAL_PROMPT='0',PYTHONDONTWRITEBYTECODE='1')
    result=subprocess.run(argv,cwd=cwd,env=env,text=True,capture_output=True,timeout=timeout)
    if result.returncode: raise RuntimeError('Command failed: '+Path(argv[0]).name+' ('+str(result.returncode)+')')
    return result.stdout

def safe_location(value):
    from urllib.parse import urlsplit, parse_qsl
    u=urlsplit(value)
    secret=any(re.search(r'(token|secret|password|authorization|signature|credential|api.?key)',k,re.I) for k,v in parse_qsl(u.query))
    if u.scheme in ('http','https') and (u.username or u.password or secret):
        raise ValueError('Supply credential-free URLs without secrets; use existing authentication')
    return value
