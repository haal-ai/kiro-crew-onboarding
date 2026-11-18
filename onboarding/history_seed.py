"""Import only explicit read-only history evidence, never credentials or runtimes.

Listing pages are deliberately not imported: a new app window must enumerate
merged PRs itself. Imported membership/file evidence retains exact source hashes.
"""
import json
import re
from pathlib import Path
from .common import read,write,capture,digest,now
from .history import repo_id
from .practice_reviews import slug


def seed(root,source,repositories):
    root=Path(root);source=Path(source).expanduser().resolve()
    if not source.is_dir():raise ValueError('Select an existing history evidence directory')
    imported={'commits':0,'pulls':0,'deep':0,'jira':0};indexpath=root/'history/api-index.json';index=read(indexpath) if indexpath.exists() else {}
    for repository in repositories:
        name=slug(repository).split('/')[1];folder=source/name
        for path in (folder/'details').glob('*.json'):
            detail=read(path);sha=path.stem
            if (root/'history/details'/repo_id(repository)/(sha+'.json')).exists():continue
            meta_path=folder/'commit-metadata'/(sha+'.json')
            if not detail.get('complete') or not re.fullmatch('[0-9a-f]{40}',sha) or detail.get('sha')!=sha or detail.get('uri')!=repository.removesuffix('.git')+'/commit/'+sha:continue
            meta=read(meta_path) if meta_path.exists() else None
            if meta and (meta.get('sha')!=sha or meta.get('html_url')!=repository.removesuffix('.git')+'/commit/'+sha):continue
            refs=[capture(root,p.read_bytes(),{'source_type':'imported-github-evidence','origin_file':str(p),'origin_sha256':digest(p.read_bytes()),'uri':detail.get('uri')}) for p in ([path,meta_path] if meta else [path])]
            write(root/'history/details'/repo_id(repository)/(sha+'.json'),dict(complete=True,sha=sha,metadata=meta,files=detail['files'],raw_evidence=refs,imported_at=now(),provenance='Prior captured immutable commit/file metadata; not a new API retrieval.'))
            imported['commits']+=1
        for path in (folder/'pulls').glob('*.json'):
            value=read(path)
            if (root/'history/pulls'/repo_id(repository)/path.name).exists():continue
            if value.get('schema_version')!=2 or not value.get('uri','').startswith(repository.removesuffix('.git')+'/pull/'):continue
            members=value.get('member_records',[])
            if len(members)!=value.get('commit_count') or {c['sha'] for c in members}!=set(value.get('commits',[])):continue
            ref=capture(root,path.read_bytes(),{'source_type':'imported-github-pr','origin_file':str(path),'origin_sha256':digest(path.read_bytes()),'uri':value['uri']})
            rows=[dict(sha=c['sha'],commit=dict(author=c['author'],committer={'date':c['date']},message=c['message'])) for c in members]
            write(root/'history/pulls'/repo_id(repository)/(str(value['number'])+'.json'),dict(complete=True,members=rows,raw_evidence=[ref],provenance='Normalised prior captured PR member records; independently checked membership count.'))
            imported['pulls']+=1
        # Deep evidence is already endpoint-addressed. Keep raw source wrappers too.
        for path in (source/'deep'/name).glob('*/*.json'):
            value=read(path)
            endpoint=value.get('endpoint','')
            if not value.get('complete') or 'data' not in value or not endpoint.startswith('repos/'+slug(repository)+'/'):continue
            original=capture(root,path.read_bytes(),{'source_type':'imported-github-deep','origin_file':str(path),'origin_sha256':digest(path.read_bytes())})
            data=value['data']
            if isinstance(data,list):
                for start in range(0,len(data)+1,100):
                    page=data[start:start+100];route=endpoint+'?per_page=100&page='+str(start//100+1)
                    raw=json.dumps(dict(endpoint=route,retrieved_at=value.get('retrieved_at'),data=page,imported_evidence=original,imported=True),ensure_ascii=False)
                    if digest(route.encode()) not in index:index[digest(route.encode())]=capture(root,raw,{'source_type':'imported-normalised-api-page','uri':'https://api.github.com/'+route})
                    if len(page)<100:break
            else:
                raw=json.dumps(dict(endpoint=endpoint,retrieved_at=value.get('retrieved_at'),data=data,imported_evidence=original,imported=True),ensure_ascii=False)
                if digest(endpoint.encode()) not in index:index[digest(endpoint.encode())]=capture(root,raw,{'source_type':'imported-api-response','uri':'https://api.github.com/'+endpoint})
            imported['deep']+=1
    for path in (source/'deep/jira').glob('*.json'):
        value=read(path);key=path.stem
        if (root/'history/jira'/(key+'.json')).exists():continue
        if not re.fullmatch('[A-Z]{2,8}-[0-9]+',key) or not value.get('complete') or not isinstance(value.get('data'),dict):continue
        data=value['data'];uri=value.get('uri','');origin_uri=uri
        suffix='/rest/api/2/issue/'+key
        if uri.endswith(suffix):uri=uri[:-len(suffix)]+'/browse/'+key
        if data.get('key')!=key or not uri.endswith('/browse/'+key):continue
        ref=capture(root,path.read_bytes(),dict(source_type='imported-jira-evidence',origin_file=str(path),origin_sha256=digest(path.read_bytes()),uri=origin_uri))
        names=data.get('names',{});fields=data.get('fields',{})
        record=dict(key=key,uri=uri,provenance='jira-requirement',data=data,comments=value.get('comments',[]),acceptance_criteria={k:v for k,v in fields.items() if re.search('acceptance|definition of done',names.get(k,''),re.I)},linked={},linked_examined=False,gaps=[],complete=True,evidence=ref,retrieved_at=value.get('retrieved_at'),imported=True)
        write(root/'history/jira'/(key+'.json'),record);imported['jira']+=1
    write(indexpath,index);receipt=dict(source=str(source),imported=imported,listing_pages_imported=False,credentials_copied=False,created_at=now())
    write(root/'history/seed-receipt.json',receipt);return receipt
