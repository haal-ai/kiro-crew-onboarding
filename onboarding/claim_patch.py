"""Materialize bounded claim deltas without rewriting unrelated graph content."""
import copy
from pathlib import Path
from .common import contained,digest,read


def materialize(root,task,proposal):
    if task.get('flow_projection'):
        from .flow_patch import materialize as materialize_flow
        return materialize_flow(root,task,proposal)
    completion=task.get('completion_projection')
    if completion and completion.get('sparse'):
        fields={'claim_updates','completion_metadata'}
        if completion.get('new_claim_slots'): fields|={'new_claims','node_claim_updates'}
        if set(proposal)!=fields or not isinstance(proposal['completion_metadata'],dict):
            raise ValueError('Sparse completion must use only assigned delta and completion fields')
        metadata=copy.deepcopy(proposal['completion_metadata']);metadata_aliases=[]
        for field in ('coverage_limitations','scoped_limitations'):
            if field not in metadata: continue
            limits=metadata.pop(field);evidence=metadata.get('completion_evidence')
            if not isinstance(limits,(list,dict)) or not isinstance(evidence,dict): raise ValueError('Coverage limitations require scoped completion evidence')
            if field in evidence and evidence[field]!=limits: raise ValueError('Conflicting coverage limitations')
            evidence[field]=limits;metadata_aliases.append({'field':'completion_metadata.'+field,'canonical':'completion_metadata.completion_evidence.'+field})
        allowed_metadata={'assessment_complete','extraction_complete','completion_scope','completion_evidence','remaining_in_scope_gaps'}
        if set(metadata)!=allowed_metadata or any(type(metadata[key]) is not bool for key in ('assessment_complete','extraction_complete')) or not isinstance(metadata['remaining_in_scope_gaps'],list) or not metadata['completion_scope'] or not metadata['completion_evidence']:
            raise ValueError('Sparse completion requires explicit scope, evidence and remaining gaps')
        nested=dict(task,claim_projection=completion);nested.pop('completion_projection')
        value,receipt=materialize(root,nested,{k:v for k,v in proposal.items() if k!='completion_metadata'})
        value['document'].setdefault('metadata',{}).update(copy.deepcopy(metadata))
        receipt['contract']='scoped-extraction-completion-v2'
        receipt.setdefault('serialization_aliases',[]).extend(metadata_aliases)
        return value,receipt
    if completion:
        preimage=contained(Path(root),completion['preimage'])
        expected_hash=task.get('input_hashes',{}).get(str(preimage))
        if not expected_hash or digest(preimage.read_bytes())!=expected_hash:
            raise ValueError('Completion preimage changed')
        before=read(preimage);originals={c['id']:c for c in before['claims']}
        current={c['id']:c for c in proposal.get('claims',[])}
        if len(current)!=len(proposal.get('claims',[])) or not originals.keys()<=current.keys():
            raise ValueError('Completion must preserve existing claim identities')
        allowed=set(completion['claim_ids'])
        if any(current[cid]!=claim for cid,claim in originals.items() if cid not in allowed):
            raise ValueError('Completion changed an unflagged claim')
        delta={'claim_updates':[current[cid] for cid in sorted(allowed)]}
        if completion.get('new_claim_slots'):
            delta.update(new_claims=[c for c in proposal['claims'] if c['id'] not in originals],node_claim_updates=[])
            old_nodes={n['id']:n for n in before['document']['nodes']}
            for node in proposal.get('document',{}).get('nodes',[]):
                if node['id'] not in old_nodes: raise ValueError('Completion invented topology')
                extra=[cid for cid in node['claim_ids'] if cid not in old_nodes[node['id']]['claim_ids']]
                if extra: delta['node_claim_updates'].append({'id':node['id'],'claim_ids':extra})
        if allowed or completion.get('new_claim_slots'):
            nested=dict(task,claim_projection=completion);nested.pop('completion_projection')
            value,receipt=materialize(root,nested,delta)
        else:
            value=copy.deepcopy(before)
            receipt={'preimage_sha256':expected_hash,'claim_ids':[]}
        metadata=proposal.get('document',{}).get('metadata',{})
        original_metadata=before['document'].get('metadata',{})
        mutable={'assessment_complete','extraction_complete','completion_scope','completion_evidence','remaining_in_scope_gaps'}
        if any(metadata.get(k)!=original_metadata.get(k) for k in set(metadata)|set(original_metadata) if k not in mutable):
            raise ValueError('Completion changed unrelated metadata')
        value['document']['metadata']=copy.deepcopy(metadata)
        if value!=proposal: raise ValueError('Completion changed unrelated graph content')
        receipt['contract']='scoped-extraction-completion-v1'
        return value,receipt
    spec=task.get('claim_projection')
    if spec is None: return proposal,None
    if not task['name'].startswith(('intended_','repo_')):
        raise ValueError('Claim projection is restricted to primary extraction')
    slots=spec.get('new_claim_slots',{})
    fields={'claim_updates','new_claims','node_claim_updates'} if slots else {'claim_updates'}
    if set(proposal)!=fields:
        raise ValueError('Claim projection cannot replace graph or metadata')
    preimage=contained(Path(root),spec['preimage'])
    expected=task.get('input_hashes',{}).get(str(preimage))
    if not expected or digest(preimage.read_bytes())!=expected:
        raise ValueError('Claim projection preimage changed')
    before=read(preimage);updates=proposal['claim_updates'];allowed=set(spec['claim_ids'])
    if (not allowed and not slots) or not isinstance(updates,list):
        raise ValueError('Claim projection requires flagged claim updates')
    ids=[c.get('id') for c in updates if isinstance(c,dict)]
    if len(ids)!=len(updates) or len(ids)!=len(set(ids)) or set(ids)!=allowed:
        raise ValueError('Claim projection must update exactly the flagged identities')
    originals={c['id']:c for c in before['claims']}
    if not allowed<=originals.keys():
        raise ValueError('Claim projection cannot add claim identities')
    value=copy.deepcopy(before);replacement={c['id']:c for c in updates}
    value['claims']=[copy.deepcopy(replacement.get(c['id'],c)) for c in before['claims']]
    added=[];aliases=[]
    if slots:
        fresh=proposal['new_claims'];links=proposal['node_claim_updates']
        if not isinstance(fresh,list) or not isinstance(links,list):
            raise ValueError('New evidence requires claim and attachment lists')
        added=[c.get('id') for c in fresh if isinstance(c,dict)]
        if len(added)!=len(fresh) or len(added)!=len(set(added)) or not set(added)<=slots.keys() or set(added)&originals.keys():
            raise ValueError('New evidence is outside assigned claim slots')
        for claim in fresh:
            if not claim.get('sources') or any(s.get('repository')!=spec['repository'] for s in claim['sources']):
                raise ValueError('New evidence must cite only its assigned pinned repository')
        nodes={n['id']:n for n in value['document']['nodes']};attached=set();seen=set()
        for index,link in enumerate(links):
            if isinstance(link,dict) and 'node_id' in link:
                link=dict(link)
                if 'id' in link and link['id']!=link['node_id']: raise ValueError('Conflicting node identity aliases')
                link['id']=link.pop('node_id');aliases.append({'field':'node_claim_updates.node_id','canonical':'id','index':index})
            if not isinstance(link,dict) or set(link)!={'id','claim_ids'} or link['id'] not in nodes or link['id'] in seen:
                raise ValueError('New evidence may attach only to existing owned nodes')
            refs=link['claim_ids']
            if not isinstance(refs,list) or not refs or len(refs)!=len(set(refs)) or not set(refs)<=set(added)|set(nodes[link['id']].get('claim_ids',[])):
                raise ValueError('Attachments may contain only assigned new evidence')
            seen.add(link['id']);attached.update(set(refs)&set(added))
            nodes[link['id']]['claim_ids']=list(dict.fromkeys(nodes[link['id']].get('claim_ids',[])+refs))
        if attached!=set(added): raise ValueError('Every new claim requires an existing-node attachment')
        value['claims'].extend(copy.deepcopy(fresh))
    return value,{'contract':'flagged-claim-projection-v1','preimage_sha256':expected,
                  'claim_ids':sorted(allowed|set(added)),'updated_claim_ids':sorted(allowed),
                  'new_claim_ids':sorted(added),'review_snapshot_sha256':spec['review_snapshot_sha256'],'serialization_aliases':aliases}
