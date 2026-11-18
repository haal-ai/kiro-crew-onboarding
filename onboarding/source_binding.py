"""Bind compact code locators to immutable capture identity, never invent facts."""
import copy
from .evidence import verify_source, document_identity


def bind(root,proposal,capture):
    value=copy.deepcopy(proposal);receipts=[]
    def visit(node):
        if isinstance(node,list):
            for item in node: visit(item)
        elif isinstance(node,dict):
            keys={'source_id','version','path','line_start','line_end'}
            from .registration_evidence import matches as registered,verify as verify_registration
            if registered(node):
                missing=[]
                if 'retrieved_at' not in node:node['retrieved_at']=capture['captured_at'];missing.append('retrieved_at')
                checked=verify_registration(root,node,capture)
                if missing:receipts.append(dict(checked,bound_identity_fields=missing))
                return
            inventory=[(repo,b) for repo,b in capture['baselines'].items() if b.get('source_id')==node.get('source_id') and b['commit']==node.get('version') and node.get('uri')==repo.removesuffix('.git')+'/tree/'+b['commit'] and not node.get('path')]
            if len(inventory)==1:
                repo,baseline=inventory[0];checked=verify_source(node,root,capture['records'],capture['baselines']);missing=[]
                for key,expected in dict(repository=repo,commit=baseline['commit'],retrieved_at=node.get('retrieved_at') or baseline.get('captured_at')).items():
                    if key not in node:
                        if not expected:raise ValueError('Captured tree inventory identity is unavailable')
                        node[key]=expected;missing.append(key)
                if missing:receipts.append(dict(checked,bound_identity_fields=missing))
            elif keys<=node.keys():
                matches=[(repo,b) for repo,b in capture['baselines'].items() if b.get('source_id')==node['source_id'] and b['commit']==node['version']]
                if len(matches)!=1: raise ValueError('Compact code citation does not identify one captured baseline')
                repo,baseline=matches[0]
                for key,expected in (('repository',repo),('commit',baseline['commit'])):
                    if key in node and node[key]!=expected: raise ValueError('Compact code citation conflicts with its captured '+key)
                missing=[]
                defaults={'repository':repo,'commit':baseline['commit'],
                          'uri':repo.removesuffix('.git')+'/blob/'+baseline['commit']+'/'+node['path']+'#L'+str(node['line_start'])+'-L'+str(node['line_end']),
                          'retrieved_at':node.get('retrieved_at') or baseline.get('captured_at'),
                          'locator':node.get('symbol') or node['path']+':L'+str(node['line_start'])+'-L'+str(node['line_end'])}
                if not defaults['retrieved_at']: raise ValueError('Captured code retrieval time is unavailable')
                for key,expected in defaults.items():
                    if key not in node: node[key]=expected;missing.append(key)
                checked=verify_source(node,root,capture['records'],capture['baselines'])
                if missing:receipts.append(dict(checked,bound_identity_fields=missing))
            elif {'source_id','uri','version','locator'}<=node.keys() and 'retrieved_at' not in node:
                matches=[r for r in capture['records'] if r['source_id']==node['source_id'] and str(r['version'])==str(node['version']) and document_identity(r['uri'])==document_identity(node['uri'])]
                if len(matches)!=1 or not matches[0].get('retrieved_at'): raise ValueError('Document citation does not identify one timestamped capture')
                checked=verify_source(node,root,capture['records'],capture['baselines'])
                node['retrieved_at']=matches[0]['retrieved_at'];receipts.append(dict(checked,bound_identity_fields=['retrieved_at']))
            for child in list(node.values()): visit(child)
    visit(value)
    return value,receipts
