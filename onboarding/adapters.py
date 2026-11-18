"""Read-only source adapters. All calls run in the isolated worker, never the host loop."""
import base64
import json
import re
import socket
import subprocess
import os
from pathlib import Path
from urllib.parse import urlsplit, quote, urljoin, unquote, parse_qs
import requests
from .common import capture, command, now, safe_location

class Gate(Exception):
    def __init__(self,state,action,layer='authentication'):
        self.state,self.action,self.layer=state,action,layer
        super().__init__(action)

def get(url, session=None):
    s=session or requests.Session()
    r=s.get(url,timeout=(10,45),allow_redirects=False)
    if r.status_code in (401,403): raise Gate('auth-gated','Sign in to the existing approved connection and verify source permission.')
    if 300<=r.status_code<400: raise Gate('ambiguous','Verify the redirected source URL and approved sign-in route.','http-redirect')
    r.raise_for_status()
    if 'text/html' in r.headers.get('Content-Type','') and re.search(r'<title>[^<]*(sign in|login|log in)',r.text,re.I):
        raise Gate('auth-gated','Complete interactive sign-in through the approved connection.')
    return r

class Adapter:
    def __init__(self,source,root,token_provider=None):
        self.s=source;self.root=Path(root);self.type=source['type'];self.location=safe_location(source['location']);self.token_provider=token_provider
        self.session=None
    def record(self,content,**meta):
        defaults=dict(source_id=self.s['id'],source_type=self.type,uri=self.location,owner=self.s.get('owner','solution-owner'));defaults.update(meta)
        return capture(self.root,content,defaults)
    def confluence(self,url):
        from .confluence_access import read_cdp_cookies,build_session_from_cookies
        host=urlsplit(url).hostname
        cookies=read_cdp_cookies(port=9222,host_filter=host,timeout=10)
        if not cookies: raise Gate('auth-gated','Open the existing debug Chrome on port 9222 and sign in to '+host+'.')
        self.session=build_session_from_cookies(cookies);base=urlsplit(url)._replace(path='',query='',fragment='').geturl()
        page=re.search(r'/pages/(\d+)',url);space=re.search(r'/spaces/([^/]+)',url)
        probe=base+'/wiki/rest/api/content/'+page[1]+'?expand=space,version' if page else base+'/wiki/rest/api/space/'+quote(space[1] if space else '')
        obj=get(probe,self.session).json()
        self.base=base;self.space=obj.get('space',{}).get('key') or (space[1] if space else obj.get('key'))
        if not self.space: raise Gate('ambiguous','Supply a Confluence space or page URL with a resolvable space.','scope')
        return {'target':probe,'http_status':200,'space':self.space,'recipe':'in-memory live CDP 9222; vendored read-only access engine'}
    def microsoft(self,url):
        if self.token_provider is None:
            from .ms_connection import GraphSession
            self.session=GraphSession(self.type)
        else:
            token=self.token_provider(self.type)
            if not token: raise Gate('auth-gated','Sign in through the approved Microsoft connection.')
            self.session=requests.Session();self.session.headers['Authorization']='Bearer '+token
        if self.type=='teams':
            query=parse_qs(urlsplit(url).query);match=re.search(r'/channel/([^/]+)',url)
            team=self.s.get('team_id') or query.get('groupId',[None])[0];channel=self.s.get('channel_id') or (unquote(match[1]) if match else None)
            if not team or not channel:
                m=re.search(r'/channel/([^/]+)/[^?]*',url)
                raise Gate('ambiguous','Supply actual team_id and channel_id in the job source; do not infer identifiers.','scope')
            self.endpoint='https://graph.microsoft.com/v1.0/teams/'+quote(team,safe='')+'/channels/'+quote(channel,safe='')+'/messages'
        else:
            drive=self.s.get('drive_id');item=self.s.get('item_id')
            if drive and item: self.endpoint=f'https://graph.microsoft.com/v1.0/drives/{quote(drive,safe="")}/items/{quote(item,safe="")}'
            else:
                sid='u!'+base64.urlsafe_b64encode(url.encode()).decode().rstrip('=')
                self.endpoint='https://graph.microsoft.com/v1.0/shares/'+sid+'/driveItem'
        obj=get(self.endpoint,self.session).json();self.ms_probe=obj
        return {'target':self.endpoint,'http_status':200,'recipe':'approved in-memory Microsoft Graph connector'}
    def audit(self):
        attempts=[];result=None
        for location in [self.location]+self.s.get('alternatives',[]):
            safe_location(location)
            try:
                if self.type=='local':
                    p=Path(location).expanduser().resolve()
                    if not p.exists(): raise Gate('ambiguous','Provide an existing readable local path.','filesystem')
                    f=next((x for x in p.rglob('*') if x.is_file() and not x.is_symlink()),None) if p.is_dir() else p
                    if not f: raise Gate('ambiguous','Supply a nonempty source with at least one readable file.','filesystem')
                    with f.open('rb') as stream: stream.read(1)
                    recipe={'target':str(p),'recipe':'read-only local filesystem','real_read':bool(f)}
                elif self.type=='git':
                    probe=subprocess.run(['git','ls-remote','--',location,'HEAD'],env=dict(os.environ,GIT_TERMINAL_PROMPT='0'),text=True,capture_output=True,timeout=60)
                    if probe.returncode:
                        diagnostic=probe.stderr.lower()
                        if any(x in diagnostic for x in ('could not resolve','timed out','failed to connect','network is unreachable')):
                            raise Gate('network-gated','Connect the required network/VPN and check repository host reachability.','git-dns-tcp')
                        if any(x in diagnostic for x in ('authentication failed','permission denied','could not read username','403','401')):
                            raise Gate('auth-gated','Sign in through the existing git/gh connection and verify repository permission.','git-authentication')
                        raise Gate('ambiguous','Verify the repository location and approved read access.','git-exit-'+str(probe.returncode))
                    output=probe.stdout
                    if not output.strip():
                        refs=subprocess.run(['git','ls-remote','--',location],env=dict(os.environ,GIT_TERMINAL_PROMPT='0'),text=True,capture_output=True,timeout=60)
                        if refs.returncode or refs.stdout.strip():raise Gate('ambiguous','Repository has no readable default HEAD; confirm ref and permission.','git')
                        self.empty_repository=True
                        recipe={'target':location,'recipe':'successful read-only HEAD and full refs retrieval; repository has no refs','empty_repository':True}
                    else:recipe={'target':location,'recipe':'existing git credentials; noninteractive','head':output.split()[0]}
                elif self.type=='confluence': recipe=self.confluence(location)
                elif self.type in ('teams','sharepoint'): recipe=self.microsoft(location)
                elif self.type=='html':
                    try:
                        r=get(location)
                        recipe_name='approved public HTTP GET'
                    except Gate as original:
                        if original.state not in ('auth-gated','ambiguous'): raise
                        from .confluence_access import read_cdp_cookies,build_session_from_cookies
                        try: cookies=read_cdp_cookies(port=9222,host_filter=urlsplit(location).hostname,timeout=10)
                        except Exception: raise original from None
                        if not cookies: raise original
                        self.session=build_session_from_cookies(cookies)
                        r=get(location,self.session)
                        recipe_name='approved existing CDP 9222 sign-in; cookies retained in memory'
                    recipe={'target':location,'recipe':recipe_name,'http_status':r.status_code}
                else: raise ValueError('Unknown source type')
                attempts.append(dict(recipe,state='reachable',at=now()));self.location=location;result='reachable';break
            except Gate as e: attempts.append({'target':location,'state':e.state,'layer':e.layer,'next_human_action':e.action,'at':now()})
            except (requests.Timeout,requests.ConnectionError,socket.gaierror,subprocess.TimeoutExpired): attempts.append({'target':location,'state':'network-gated','layer':'dns-tcp-tls','next_human_action':'Connect the required VPN/network and verify DNS/TCP reachability.','at':now()})
            except Exception as e: attempts.append({'target':location,'state':'ambiguous','layer':type(e).__name__,'next_human_action':'Verify the exact source and approved read access; diagnostics retain no secrets.','at':now()})
        return dict(self.s,access_state=result or attempts[-1]['state'],attempts=attempts,checked_at=now())
    def capture(self):
        if self.type=='local':
            p=Path(self.location).expanduser().resolve();files=sorted(p.rglob('*')) if p.is_dir() else [p];records=[];excluded=[]
            for f in files:
                if not f.is_file(): continue
                if f.is_symlink() or '.git' in f.parts or '.venv' in f.parts or 'node_modules' in f.parts:
                    excluded.append(str(f));continue
                if f.is_relative_to(self.root): raise ValueError('Source must not contain the output workspace')
                data=f.read_bytes();records.append(self.record(data,title=f.name,source_path=str(f),version=__import__('hashlib').sha256(data).hexdigest()))
            return records,{'complete':True,'captured':len(records),'excluded':excluded,'scope':'supplied local path; symlinks/runtime directories excluded'}
        if self.type=='git':
            if getattr(self,'empty_repository',False):return [],dict(complete=True,repository=self.location,empty_repository=True,commit=None,source_id=self.s['id'],captured_at=now())
            target=self.root/'repos'/self.s['id'];target.parent.mkdir(parents=True,exist_ok=True)
            if target.exists(): raise FileExistsError('Pinned capture exists; start a new job to refresh')
            command(['git','clone','--no-checkout','--',self.location,str(target)],timeout=300)
            sha=command(['git','rev-parse',self.s.get('ref','HEAD')+'^{commit}'],cwd=target).strip()
            command(['git','checkout','--detach',sha],cwd=target,timeout=120)
            return [],{'complete':True,'repository':self.location,'commit':sha,'local_path':str(target.relative_to(self.root)),'captured_at':now(),'source_id':self.s['id']}
        if self.type=='confluence':
            if self.session is None: self.confluence(self.location)
            url=self.base+'/wiki/rest/api/content?spaceKey='+quote(self.space)+'&limit=100&expand=body.storage,version,ancestors,metadata.labels'
            records=[];failures=[];seen=set();inventory=[]
            while url:
                if url in seen: raise ValueError('Repeated Confluence pagination URL')
                seen.add(url);batch=get(url,self.session).json()
                for page in batch.get('results',[]):
                    inventory.append({'id':page['id'],'version':page.get('version',{}).get('number'),'title':page.get('title')})
                    try:
                        if not page.get('body',{}).get('storage'): page=get(self.base+'/wiki/rest/api/content/'+page['id']+'?expand=body.storage,version,ancestors,metadata.labels',self.session).json()
                        records.append(self.record(json.dumps(page,ensure_ascii=False),title=page['title'],page_id=page['id'],version=str(page['version']['number']),ancestors=[x['id'] for x in page.get('ancestors',[])],labels=[x['name'] for x in page.get('metadata',{}).get('labels',{}).get('results',[])],modified_at=page['version'].get('when'),uri=self.base+'/wiki/spaces/'+self.space+'/pages/'+page['id']))
                    except Exception as e: failures.append({'page_id':page['id'],'error_type':type(e).__name__})
                nxt=batch.get('_links',{}).get('next')
                if nxt and nxt.startswith('/rest/'): url=self.base+'/wiki'+nxt
                elif nxt: url=urljoin(url,nxt)
                else: url=None
                if url and urlsplit(url).netloc!=urlsplit(self.base).netloc: raise ValueError('Cross-host pagination refused')
            return records,{'complete':not failures,'space':self.space,'inventory':inventory,'failed_captures':failures,'attachments':'not captured; claims requiring attachments must remain gaps'}
        if self.type=='html':
            r=get(self.location,self.session);return [self.record(r.content,title=self.location,version=r.headers.get('ETag') or __import__('hashlib').sha256(r.content).hexdigest())],{'complete':True,'scope':'supplied URL only; no recursive crawl'}
        if self.type=='teams':
            records=[];url=self.endpoint
            while url:
                if urlsplit(url).hostname!='graph.microsoft.com': raise ValueError('Unapproved pagination host')
                obj=get(url,self.session).json()
                for msg in obj.get('value',[]):
                    records.append(self.record(json.dumps(msg),title=msg.get('subject') or msg['id'],version=msg.get('lastModifiedDateTime','unknown'),message_id=msg['id']))
                    reply_url=self.endpoint+'/'+quote(msg['id'],safe='')+'/replies'
                    while reply_url:
                        if urlsplit(reply_url).hostname!='graph.microsoft.com': raise ValueError('Unapproved pagination host')
                        replies=get(reply_url,self.session).json()
                        for reply in replies.get('value',[]): records.append(self.record(json.dumps(reply),title=reply['id'],version=reply.get('lastModifiedDateTime','unknown'),message_id=reply['id']))
                        reply_url=replies.get('@odata.nextLink')
                url=obj.get('@odata.nextLink')
            return records,{'complete':True,'scope':'configured channel messages and replies','attachments':'not captured'}
        if self.type=='sharepoint':
            records=[];seen=set()
            def walk(item,endpoint):
                if endpoint in seen: return
                seen.add(endpoint)
                if 'folder' in item:
                    url=endpoint+'/children'
                    while url:
                        if urlsplit(url).hostname!='graph.microsoft.com': raise ValueError('Unapproved pagination host')
                        obj=get(url,self.session).json()
                        for child in obj.get('value',[]):
                            drive=child.get('parentReference',{}).get('driveId')
                            walk(child,'https://graph.microsoft.com/v1.0/drives/'+quote(drive,safe='')+'/items/'+quote(child['id'],safe=''))
                        url=obj.get('@odata.nextLink')
                else:
                    r=self.session.get(endpoint+'/content',timeout=(10,45),allow_redirects=False)
                    if r.status_code in (301,302,303,307,308):
                        download=r.headers.get('Location','');host=urlsplit(download).hostname or ''
                        if urlsplit(download).scheme!='https' or not (host.endswith('.sharepoint.com') or host.endswith('.sharepointonline.com') or host.endswith('.1drv.com')): raise ValueError('Unapproved SharePoint download redirect')
                        r=get(download)  # fresh session: never forward the Graph bearer token
                    else: r.raise_for_status()
                    records.append(self.record(r.content,title=item['name'],version=item.get('eTag','unknown'),item_id=item['id']))
            walk(self.ms_probe,self.endpoint)
            return records,{'complete':True,'scope':'configured folder tree'}
        raise ValueError('Unknown capture adapter')
