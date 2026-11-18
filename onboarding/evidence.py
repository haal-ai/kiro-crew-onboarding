"""Counter-verify every supporting citation against immutable local evidence."""
import hashlib
import json
from urllib.parse import urlsplit
import re
from pathlib import Path
from .common import contained,read,command,digest


def document_identity(uri):
    u=urlsplit(uri);match=re.search(r'/pages/(\d+)',u.path)
    return (u.scheme,u.netloc,match[1]) if match else (u.scheme,u.netloc,u.path)


def verify_source(source,root,records,baselines):
    sid=source['source_id']
    if re.fullmatch(r'[0-9a-f]{64}',str(source.get('version',''))) and re.fullmatch(r'https://github.com/[\w.-]+/[\w.-]+/pull/\d+#discussion_r\d+',source.get('uri','')):
        from .practice_reviews import verify_comment
        return verify_comment(root,source,baselines)
    from .registration_evidence import matches as registered,verify as verify_registration
    if registered(source):return verify_registration(root,source)
    from .assignment_evidence import matches, verify
    if matches(root,source):return verify(root,source,records)
    inventory=[(repo,b) for repo,b in baselines.items() if b.get('source_id')==sid and b['commit']==source['version'] and source.get('uri')==repo.removesuffix('.git')+'/tree/'+b['commit'] and not source.get('path')]
    if len(inventory)==1:
        repo,baseline=inventory[0]
        if source.get('repository',repo)!=repo or source.get('commit',baseline['commit'])!=baseline['commit']:raise ValueError('Conflicting tree-inventory identity')
        text=command(['git','ls-tree','-r',baseline['commit']],cwd=contained(root,baseline['local_path']))
        if source.get('excerpt') not in (text,text.rstrip('\n')):raise ValueError('Complete pinned tree inventory excerpt mismatch')
        return dict(source_id=sid,commit=baseline['commit'],evidence_kind='git-tree-inventory',entry_count=len(text.splitlines()),tree_inventory_sha256=digest(text.encode()),verified=True)
    if source.get('commit') or source.get('repository'):
        repo=source['repository'];baseline=baselines[repo]
        if source['commit']!=baseline['commit'] or not re.fullmatch(r'[0-9a-f]{40}',source['commit']): raise ValueError('Inconsistent repository baseline')
        path=source['path'];contained(root/baseline['local_path'],path)
        if ':' in path or path.startswith('-'): raise ValueError('Invalid code path')
        if 'line_start' not in source and 'line_end' not in source:
            # Structural citations prove only a named tree/gitlink entry.
            expected_uri=repo.removesuffix('.git')+'/tree/'+baseline['commit']+'/'+path
            if source.get('uri')!=expected_uri or source.get('version')!=baseline['commit'] or baseline.get('source_id')!=sid:
                raise ValueError('Structural citation must identify its captured tree baseline')
            rows=[r for r in command(['git','ls-tree','-z',baseline['commit'],'--',path],cwd=contained(root,baseline['local_path'])).split('\0') if r]
            if len(rows)!=1:raise ValueError('Structural citation needs one exact tree entry')
            metadata,filename=rows[0].split('\t',1);mode,kind,object_id=metadata.split()
            if filename!=path or (mode,kind) not in (('160000','commit'),('040000','tree')):
                raise ValueError('Structural citation cannot replace a file-content citation')
            if source.get('excerpt')!=rows[0]:raise ValueError('Pinned tree-entry excerpt mismatch')
            return dict(source_id=sid,commit=baseline['commit'],path=path,evidence_kind='git-tree-entry',git_mode=mode,git_object_sha=object_id,tree_entry_sha256=digest(rows[0].encode()),verified=True)
        if baseline.get('capture_kind')=='pinned-files':
            entry=baseline['files'][path]
            raw=contained(root,entry['local_path']).read_bytes()
            if entry['commit']!=source['commit'] or digest(raw)!=entry['sha256']: raise ValueError('Pinned file capture mismatch')
            blob=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
            if blob!=entry['git_blob_sha']: raise ValueError('Pinned Git blob mismatch')
            text=raw.decode()
        else:
            text=command(['git','show',source['commit']+':'+path],cwd=contained(root,baseline['local_path']))
        start,end=source['line_start'],source['line_end'];lines=text.splitlines(keepends=True)
        if not 1<=start<=end<=len(lines): raise ValueError('Invalid source line range')
        excerpt=''.join(lines[start-1:end]);expected=source.get('excerpt_sha256')
        # Historical pilot hashes use LF-joined lines without a terminal LF.
        # Both conventions bind the same ordered lines, never different content.
        hashes={digest(excerpt.encode()),digest('\n'.join(excerpt.splitlines()).encode())}
        if expected and expected not in hashes: raise ValueError('Code excerpt hash mismatch')
        if source.get('excerpt') and source['excerpt'] not in excerpt: raise ValueError('Code excerpt absent at pinned lines')
        if not expected and not source.get('excerpt'): raise ValueError('Code citation needs exact excerpt or excerpt hash')
        return {'source_id':sid,'commit':baseline['commit'],'path':path,'line_start':start,'line_end':end,'verified':True}
    matches=[r for r in records if r['source_id']==sid and str(r['version'])==str(source['version']) and (not source.get('page_id') or str(r.get('page_id'))==str(source['page_id'])) and document_identity(r.get('uri',''))==document_identity(source.get('uri',''))]
    if not matches: raise ValueError('No captured document at cited source/version')
    for record in matches:
        raw=contained(root,record['local_path']).read_bytes()
        if digest(raw)!=record['sha256']: raise ValueError('Captured evidence hash changed')
        text=raw.decode(errors='replace');excerpt=source.get('excerpt')
        try:
            obj=json.loads(text)
            if isinstance(obj,dict) and 'body' in obj:
                text+='\n'+str(obj.get('title',''))+'\n'+obj['body'].get('storage',{}).get('value','')
        except (ValueError,TypeError): pass
        if excerpt:
            if excerpt in text:
                return {'source_id':sid,'version':source['version'],'sha256':record['sha256'],'verified':True}
    raise ValueError('Exact documentation excerpt absent from captured source/version')


def verify_claims(claims,root,records,baselines):
    receipts=[];errors=[]
    for claim in claims.values():
        if claim.get('status') in ('supported','accepted') and not claim.get('sources'):
            errors.append({'claim_id':claim.get('id'),'error':'Established claim lacks evidence','owner':claim.get('owner','solution-owner')})
        for source in claim.get('sources',[]):
            try: receipts.append(dict(verify_source(source,root,records,baselines),claim_id=claim['id']))
            except Exception as e:
                errors.append({'claim_id':claim.get('id'),'error':str(e),'owner':claim.get('owner','solution-owner'),
                               'citation':{k:source[k] for k in ('source_id','uri','version','locator','path','line_start','line_end') if k in source},
                               'rejected_excerpt':str(source.get('excerpt',''))[:240]})
    return {'passed':not errors,'verified_citations':len(receipts),'receipts':receipts,'errors':errors}
