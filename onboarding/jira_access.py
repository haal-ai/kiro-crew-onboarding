"""Vendored app-local Jira access through existing authorised CDP cookies only."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit,quote
import requests
from .common import capture,contained,read,write,now,safe_location
from .confluence_access import read_cdp_cookies,build_session_from_cookies

KEY=re.compile(r'(?<![A-Z0-9])[A-Z]{2,8}-[0-9]+(?![0-9])')


def discover(root,hint=''):
    if hint:
        u=urlsplit(safe_location(hint))
        path=re.split(r'/(?:browse|secure|plugins|issues|projects|rest)(?:/|$)',u.path)[0]
        return u._replace(path=path.rstrip('/'),query='',fragment='').geturl()
    root=Path(root);path=root/'evidence/capture.json';candidates=[]
    if path.exists():
        for record in read(path).get('records',[]):
            raw=contained(root,record['local_path']).read_text(errors='replace')
            candidates+=re.findall(r'https?://[^\s"<>\\]+?(?=/browse/[A-Z][A-Z0-9]+-\d+)',raw)
    if candidates:
        choices=sorted(set(candidates))
        return choices[0].rstrip('/') if len(choices)==1 else ''
    # Existing debug browser tabs are discovery hints, never proof of Jira access.
    try:
        tabs=requests.get('http://127.0.0.1:9222/json/list',timeout=3).json()
        choices=set()
        for tab in tabs:
            u=urlsplit(tab.get('url',''))
            if 'jira' in (u.hostname or '').lower():
                path=re.split(r'/(?:browse|secure|plugins|issues|projects)(?:/|$)',u.path)[0]
                choices.add(u.scheme+'://'+u.netloc+path.rstrip('/'))
        if len(choices)==1:return next(iter(choices))
    except (requests.RequestException,ValueError):pass
    return ''


class Jira:
    def __init__(self,root,hint=''):
        self.root=Path(root);self.base=discover(root,hint);self.session=None;self.audit={'state':'auth-gated','owner':'solution-owner','next_evidence':'Supply the trusted Jira entry URL and sign in through existing debug Chrome.'}
        if not self.base:return
        host=urlsplit(self.base).hostname
        if urlsplit(self.base).scheme not in ('http','https') or not host:raise ValueError('Invalid Jira entry URL')
        cookies=read_cdp_cookies(host_filter=host,timeout=10)
        if not cookies:return
        self.session=build_session_from_cookies(cookies)
        try:
            r=self.session.get(self.base+'/rest/api/2/myself',timeout=(8,20),allow_redirects=False)
            if r.status_code==200 and isinstance(r.json(),dict) and (r.json().get('name') or r.json().get('accountId')):
                self.audit=dict(state='reachable',uri=self.base+'/rest/api/2/myself',retrieved_at=now(),actual_json_retrieved=True)
            else:self.audit.update(http_status=r.status_code,next_evidence='Verify trusted Jira base/context path and existing browser login; a login page is not access.')
        except requests.RequestException:self.audit.update(state='network-gated',next_evidence='Restore the required network/VPN and retry Jira.')
        except ValueError:self.audit.update(next_evidence='Jira returned non-JSON; verify base/context path.')
        write(self.root/'history/jira-access.json',self.audit)

    def get(self,path,params=None):
        if self.audit['state']!='reachable':raise RuntimeError('Jira access unavailable: '+self.audit['state'])
        response=self.session.get(self.base+'/rest/api/2/'+path,params=params,timeout=(8,25),allow_redirects=False)
        if response.status_code!=200:raise RuntimeError('Jira GET HTTP '+str(response.status_code)+'; absent and inaccessible are not distinguished')
        return response.json()

    def issue(self,key,linked=True):
        if not re.fullmatch(r'[A-Z]{2,8}-[0-9]+',key):raise ValueError('Invalid Jira issue key')
        path=self.root/'history/jira'/(key+'.json')
        if path.exists():
            saved=read(path)
            if saved.get('complete') and saved.get('uri')==self.base+'/browse/'+key and (not linked or saved.get('linked_examined')):
                from .common import digest
                ref=saved.get('evidence')
                if ref and digest(contained(self.root,ref['local_path']).read_bytes())!=ref['sha256']:raise ValueError('Captured Jira evidence changed')
                return saved
        value=self.get('issue/'+quote(key),{'fields':'*all','expand':'names'})
        if value.get('key')!=key or not isinstance(value.get('fields'),dict):raise ValueError('Jira response does not identify the requested issue and fields')
        comments=[];start=0;gaps=[]
        while True:
            result=self.get('issue/'+key+'/comment',{'startAt':start,'maxResults':100});batch=result.get('comments',[]);comments+=batch
            if len(comments)>=result.get('total',len(comments)):break
            if not batch:gaps.append('Incomplete comment pagination');break
            start+=len(batch)
        fields=value.get('fields',{});names=value.get('names',{})
        acceptance={k:fields[k] for k,name in names.items() if re.search('acceptance|definition of done',name,re.I) and k in fields}
        linked_keys=sorted({i[side]['key'] for i in fields.get('issuelinks',[]) for side in ('inwardIssue','outwardIssue') if side in i})
        for k,v in fields.items():
            if ('epic' in names.get(k,'').lower() or k=='parent') and v:
                candidate=v.get('key') if isinstance(v,dict) else v
                if isinstance(candidate,str) and KEY.fullmatch(candidate):linked_keys.append(candidate)
        linked_data={}
        if linked:
            for candidate in sorted(set(linked_keys))[:20]:
                try:linked_data[candidate]=self.issue(candidate,linked=False)
                except Exception as exc:gaps.append(dict(linked_issue=candidate,reason=str(exc)))
            if len(set(linked_keys))>20:gaps.append('Linked material beyond the first twenty issues remains uninspected.')
        record=dict(key=key,provenance='jira-requirement',uri=self.base+'/browse/'+key,retrieved_at=now(),data=value,comments=comments,acceptance_criteria=acceptance,linked=linked_data,linked_examined=linked,gaps=gaps,complete=not gaps)
        record['field_gaps']=[dict(owner='solution-owner',field=name,reason='Field is empty or was not returned; no content is inferred.') for name in ('summary','description') if not fields.get(name)]
        if not acceptance:record['field_gaps'].append(dict(owner='solution-owner',field='acceptance-criteria',reason='No populated acceptance/definition-of-done field was returned. Criteria may live elsewhere.'))
        record['completeness_scope']='Issue/comments/linked retrieval only; field_gaps can still limit useful requirements.'
        ref=capture(self.root,json.dumps(record,ensure_ascii=False),dict(source_type='jira',uri=record['uri']));record['evidence']=ref
        write(path,record);return record
