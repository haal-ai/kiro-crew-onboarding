"""Data-only GET bridge to the existing installed Microsoft connection."""
import base64
import contextlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit
import requests


def allowed(url):
    u=urlsplit(url)
    paths=(r"/v1.0/teams/[^/]+/channels/[^/]+/messages(?:/[^/]+/replies)?",
           r"/v1.0/shares/[^/]+/driveItem(?:/children|/content)?",
           r"/v1.0/drives/[^/]+/items/[^/]+(?:/children|/content)?",
           r"/v1.0/me/(?:joinedTeams|drive/root)")
    return u.scheme=='https' and u.netloc=='graph.microsoft.com' and not u.fragment and any(re.fullmatch(p,u.path) for p in paths)


class GraphSession:
    def __init__(self,source_type):
        self.source_type=source_type

    def get(self,url,**kwargs):
        from .adapters import Gate
        if not allowed(url): raise Gate('ambiguous','Graph read is outside the supported source routes.','scope')
        root=Path.home()/'.kiro/crew/apps/virtual-working-engineer'
        python=root/'data/.venv/bin/python'
        if not python.is_file():
            raise Gate('auth-gated','Enable the existing Microsoft connection provider (Virtual Working Engineer) through Apps.','connection-provider')
        env=dict(os.environ,PYTHONPATH=str(root/'vendor'),HAAL_PLATFORM_SRC=str(root/'vendor'),PYTHONDONTWRITEBYTECODE='1')
        proc=subprocess.run([str(python),str(Path(__file__).resolve()),'--read',str(root)],input=json.dumps({'url':url}),text=True,capture_output=True,timeout=80,env=env)
        try: value=json.loads(proc.stdout)
        except ValueError: raise Gate('ambiguous','Installed Microsoft read provider returned no usable response.','connection-provider') from None
        if 'gate' in value: raise Gate(value['gate'],value['action'],'connection-provider')
        result=requests.Response();result.status_code=value['status'];result.url=url
        result.headers.update(value['headers']);result._content=base64.b64decode(value['content'])
        return result


def read_with_connection(root,url):
    if not allowed(url): raise ValueError('Unsupported Graph read scope')
    root=Path(root);sys.path.insert(0,str(root));sys.path.insert(0,str(root/'vendor'))
    from lib.auth_manager import auth_manager
    from backend.background_auth import _existing,acquire_silently
    broker=auth_manager._authenticator()
    # Resource selection follows the provider's actual service/audience contract.
    service='teams' if '/teams/' in url or '/joinedTeams' in url else 'outlook'
    scopes=('ChannelMessage.Read.All',) if '/messages' in url else ()
    entry=broker._registry.get(service)
    credential=entry.credential if entry is not None else {}
    provider=broker._providers[service]
    token=_existing(credential,'graph',scopes)
    if not token: token=acquire_silently(provider,'graph',scopes,credential)
    response=requests.get(url,headers={'Authorization':'Bearer '+token},timeout=(10,45),allow_redirects=False)
    # Credentials never cross the connection boundary. Preserve raw source bytes.
    headers={k:v for k,v in response.headers.items() if k.lower() in ('content-type','location')}
    return {'status':response.status_code,'headers':headers,'content':base64.b64encode(response.content).decode()}


if __name__=='__main__':
    try:
        with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            value=read_with_connection(sys.argv[2],json.load(sys.stdin)['url'])
    except Exception as exc:
        name=type(exc).__name__
        state='network-gated' if isinstance(exc,(requests.Timeout,requests.ConnectionError)) else 'auth-gated' if name in ('SignInRequired','PermissionError','KeyError') else 'ambiguous'
        value={'gate':state,'action':'Microsoft read failed ('+name+'). Verify the existing provider connection and requested source permission; no interactive login was opened.'}
    print(json.dumps(value))
