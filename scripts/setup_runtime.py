"""Provision dependencies at the destination, never in gateway Python."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / '.venv/bin/python'
STAMP = ROOT / '.venv/onboarding-runtime.json'


def fingerprint():
    return hashlib.sha256(b''.join((ROOT / p).read_bytes() for p in
        ('requirements.txt', 'package.json', 'package-lock.json'))).hexdigest()


def ready():
    try:
        return (PYTHON.is_file() and os.access(PYTHON, os.X_OK)
                and (ROOT / 'node_modules/@viz-js/viz/package.json').is_file()
                and json.loads(STAMP.read_text()).get('fingerprint') == fingerprint())
    except (OSError, ValueError):
        return False


def provision(force=False):
    if ready():
        return
    if sys.version_info < (3, 11):
        raise RuntimeError('Python 3.11+ is required. Run scripts/install.sh with a supported python3 on PATH.')
    state = ROOT / 'data/setup'
    state.mkdir(parents=True, exist_ok=True)
    # Separate processes (MCP and backend) share the same bounded lock.
    with (state / 'runtime.lock').open('a') as lock:
        deadline = time.monotonic() + 30
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise RuntimeError('Another dependency setup is still running. Retry later.')
                time.sleep(.2)
        if ready():
            return
        failure = state / 'failure.json'
        try:
            prior = json.loads(failure.read_text())
        except (OSError, ValueError):
            prior = {}
        if not force and prior.get('fingerprint') == fingerprint() and time.time() - prior.get('at', 0) < 300:
            raise RuntimeError('Dependency setup failed recently; run scripts/install.sh to retry now.')
        env = dict(os.environ, PIP_DISABLE_PIP_VERSION_CHECK='1', PIP_NO_INPUT='1',
                   PIP_REQUIRE_VIRTUALENV='true', PYTHONNOUSERSITE='1')
        env.pop('PYTHONPATH', None)
        env.pop('PYTHONHOME', None)
        try:
            subprocess.run([sys.executable, '-m', 'venv', str(ROOT / '.venv')],
                           env=env, check=True, capture_output=True, timeout=60)
            subprocess.run([str(PYTHON), '-m', 'pip', 'install', '--timeout', '30', '--retries', '1',
                            '-r', str(ROOT / 'requirements.txt')],
                           env=env, check=True, capture_output=True, timeout=300)
            subprocess.run(['npm', 'ci', '--ignore-scripts', '--no-audit', '--no-fund',
                            '--fetch-timeout=30000', '--fetch-retries=1'],
                           cwd=ROOT, env=env, check=True, capture_output=True, timeout=120)
            subprocess.run([str(PYTHON), '-c',
                            'import networkx,kuzu,jsonschema,requests,websockets,bs4,mcp,graphviz'],
                           cwd=ROOT, env=env, check=True, capture_output=True, timeout=30)
            STAMP.write_text(json.dumps({'fingerprint': fingerprint(), 'at': time.time()}) + '\n')
            if failure.exists():
                failure.unlink()
        except (OSError, subprocess.SubprocessError) as exc:
            failure.write_text(json.dumps({'fingerprint': fingerprint(), 'at': time.time(),
                                           'error_type': type(exc).__name__}) + '\n')
            # Do not expose installer output, which can include private index URLs.
            raise RuntimeError('App-local dependency setup failed (' + type(exc).__name__ +
                               '). Check Python 3.11+, npm and package-network access, then run scripts/install.sh.') from None


if __name__ == '__main__':
    try:
        provision(force='--retry' in sys.argv)
        print('onboarding v0.1.0 proof of concept: app-local dependencies ready.')
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
