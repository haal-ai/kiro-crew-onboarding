"""Explicit private workflow-data adoption; host storage and grants stay separate."""
import json
import os
from pathlib import Path
import re

APP_ROOT = Path(__file__).resolve().parents[1]
JOB_ID = re.compile(r'job_[a-f0-9]{16}')


def settings():
    path = Path(os.environ.get('KIRO_CREW_PRIVATE_CONFIG', Path.home()/'.config/kiro-crew/private-integrations.json')).expanduser()
    if not path.exists(): return {}
    try:
        value = json.loads(path.read_text()).get('onboarding', {})
        if not isinstance(value, dict): raise ValueError
        return value
    except (OSError, ValueError, TypeError, AttributeError):
        raise ValueError('Cannot read private Onboarding configuration') from None


def _plain_absolute(value):
    path = Path(value).expanduser()
    if not path.is_absolute() or any(part == '..' for part in path.parts):
        raise ValueError('Data binding requires an absolute path without parent traversal')
    if path.resolve() != path:
        raise ValueError('Data binding does not permit symlink or path aliases')
    return path


def adopted_root():
    config = settings()
    return _plain_absolute(config['legacy_data_root']) if config.get('legacy_data_root') else None


def paused():
    config = settings()
    if not config.get('legacy_data_root'): return False
    value = config.get('migration_paused', True)
    if type(value) is not bool: raise ValueError('Migration pause must be boolean')
    return value


def resolve_data_root(default=None):
    """Validate metadata only. Do not create, rename, or rewrite retained files."""
    requested = Path(default if default is not None else os.environ.get('ONBOARDING_DATA_DIR', APP_ROOT/'data')).expanduser()
    config = settings()
    if not config.get('legacy_data_root'): return requested
    root = _plain_absolute(config['legacy_data_root'])
    approved = config.get('legacy_job_ids')
    if not isinstance(approved, list) or not approved or any(not isinstance(i,str) or not JOB_ID.fullmatch(i) for i in approved) or len(set(approved)) != len(approved):
        raise ValueError('Data binding requires an exact approved job ID list')
    if not root.is_dir() or not (root/'jobs').is_dir() or not (root/'workspaces').is_dir():
        raise ValueError('Approved workflow data root is missing or incomplete')
    if requested.resolve() != root and list((requested/'jobs').glob('*/job.json')):
        raise ValueError('Competing workflow data catalogs require owner review')
    native_default = APP_ROOT/'data'
    if native_default.resolve() != root and list((native_default/'jobs').glob('*/job.json')):
        raise ValueError('Installed workflow data catalog conflicts with adopted data')
    catalogs = list((root/'jobs').glob('*/job.json'))
    ids = {p.parent.name for p in catalogs}
    if not set(approved) <= ids or (paused() and ids != set(approved)):
        raise ValueError('Workflow catalog does not match approved adoption jobs')
    for catalog in catalogs:
        try:
            identifier = catalog.parent.name
            job = json.loads(catalog.read_text())
            workspace = root/'workspaces'/identifier
            if not JOB_ID.fullmatch(identifier) or job.get('id') != identifier or job.get('workspace') != str(workspace): raise ValueError
            if _plain_absolute(catalog) != catalog or not workspace.is_dir() or _plain_absolute(workspace) != workspace: raise ValueError
            if (workspace/'control/job.json').is_file():
                bound = json.loads((workspace/'control/job.json').read_text())
                if bound.get('id') != identifier or bound.get('workspace') != str(workspace): raise ValueError
        except (OSError, ValueError, TypeError, KeyError):
            raise ValueError('Approved job workspace binding is invalid') from None
    return root


def is_adopted_workspace(root):
    legacy = adopted_root()
    path = Path(root)
    return bool(legacy and path.parent == legacy/'workspaces' and path.name in settings().get('legacy_job_ids', []))


def require_unpaused():
    if paused(): raise ValueError('Workflow migration is paused for owner verification; no work was started')
