"""GET-only, evidence-cached GitHub access with shared rate-limit stopping.

Need/change expansion uses only the configured evidence sources. No pilot
repository, organisation, bot marker, path or credential is required at runtime.
"""
import json
import subprocess
import threading
import time
from pathlib import Path
from .common import capture, contained, digest, now, read, write


class RateLimited(RuntimeError):
    pass


class GitHub:
    def __init__(self,root):
        self.root=Path(root);self.lock=threading.Lock();self.stopped=threading.Event()
        self.index_path=self.root/'history/api-index.json'
        self.index=read(self.index_path) if self.index_path.exists() else {}
        self.calls=0

    def get(self,endpoint,refresh=False):
        if not endpoint.startswith('repos/') and endpoint!='rate_limit':raise ValueError('Unsupported read-only GitHub endpoint')
        key=digest(endpoint.encode())
        with self.lock:ref=self.index.get(key)
        if ref and not refresh:
            raw=contained(self.root,ref['local_path']).read_bytes()
            if digest(raw)!=ref['sha256']:raise ValueError('History API evidence changed')
            return json.loads(raw)['data']
        if self.stopped.is_set():raise RateLimited('GitHub rate stop is active; resume after the recorded reset')
        try:result=subprocess.run(['gh','api','--include','--method','GET',endpoint],capture_output=True,text=True,timeout=45)
        except FileNotFoundError:raise RuntimeError('GitHub CLI (gh) is unavailable. Install it and use the existing authorised GitHub connection, then resume this job.') from None
        head,separator,body=result.stdout.replace('\r\n','\n').partition('\n\n')
        headers={k.lower():v.strip() for line in head.splitlines() if ':' in line for k,v in [line.split(':',1)]}
        rate={k:headers[k] for k in ('x-ratelimit-remaining','x-ratelimit-reset','retry-after') if k in headers}
        with self.lock:
            self.calls+=1;write(self.root/'history/rate.json',dict(at=now(),calls=self.calls,headers=rate))
        if result.returncode:
            if rate.get('retry-after') or rate.get('x-ratelimit-remaining')=='0' or 'rate limit' in result.stderr.lower():
                self.stopped.set();raise RateLimited('GitHub rate limited; see history/rate.json')
            # Preserve status, not arbitrary stderr which may contain remote URL parameters.
            status=head.splitlines()[0] if head.startswith('HTTP/') else 'GitHub GET failed'
            raise RuntimeError(status+' for '+endpoint.split('?')[0])
        if not separator:raise ValueError('GitHub response headers missing')
        value=json.loads(body)
        ref=capture(self.root,json.dumps(dict(endpoint=endpoint,retrieved_at=now(),data=value),ensure_ascii=False),dict(source_type='github-history',uri='https://api.github.com/'+endpoint))
        with self.lock:
            self.index[key]=ref;write(self.index_path,self.index)
        if int(rate.get('x-ratelimit-remaining','5000'))<25:self.stopped.set()
        return value

    def pages(self,endpoint,refresh=False,cap=None):
        result=[];page=1
        while True:
            values=self.get(endpoint+('&' if '?' in endpoint else '?')+'per_page=100&page='+str(page),refresh=refresh)
            if not isinstance(values,list):raise ValueError('GitHub pagination returned a non-list')
            result.extend(values)
            if cap and len(result)>=cap:raise ValueError('GitHub file-list cap reached; evidence is incomplete')
            if len(values)<100:return result
            page+=1

    def evidence(self,endpoint):
        with self.lock:ref=self.index.get(digest(endpoint.encode()))
        return dict(ref) if ref else None

    def page_evidence(self,endpoint):
        refs=[];page=1
        while True:
            route=endpoint+('&' if '?' in endpoint else '?')+'per_page=100&page='+str(page)
            ref=self.evidence(route)
            if not ref:return refs
            value=json.loads(contained(self.root,ref['local_path']).read_text())
            refs.append(dict(ref,original_retrieved_at=value.get('retrieved_at'),imported=value.get('imported',False),origin=value.get('imported_evidence')))
            if len(value['data'])<100:return refs
            page+=1
