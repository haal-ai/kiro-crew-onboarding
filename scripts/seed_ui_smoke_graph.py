"""Explicit synthetic UI fixture only; never seed or accept a real solution job."""
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from onboarding import jobs,model
from onboarding.common import capture,write
from onboarding.evidence import verify_claims
from onboarding.graphlib.cypher import export_index

def main(data,identifier):
    root,job=jobs.job_root(data,identifier)
    if job['name']!='UI graph fixture — seeded synthetic' or 'Explicit synthetic UI fixture' not in job['boundary']:
        raise ValueError('Refusing to seed anything except the designated synthetic smoke fixture')
    if (root/'graph/graph.json').exists(): raise ValueError('Fixture already seeded')
    record=capture(root,'Synthetic UI fixture: receive and return the sample request.',{'source_id':'synthetic-ui','version':'fixture-1','uri':'https://example.test/ui-smoke','source_type':'local'})
    claim={'id':'synthetic-claim','statement':'Synthetic fixture receives and returns a sample request.','status':'supported','owner':'smoke-test-only','sources':[{'source_id':'synthetic-ui','version':'fixture-1','uri':'https://example.test/ui-smoke','locator':'paragraph 1','retrieved_at':record['retrieved_at'],'excerpt':'receive and return the sample request.'}]}
    proposal={'descriptor':model.descriptor('intended'),'document':{'nodes':[{'id':'receiver','kind':'process','label':'Synthetic receiver','status':'supported','claim_ids':[claim['id']]},{'id':'caller','kind':'entity','label':'Synthetic caller','status':'supported','claim_ids':[claim['id']]}],'edges':[{'id':'request','source':'caller','destination':'receiver','label':'sample request','claim_ids':[claim['id']]},{'id':'response','source':'receiver','destination':'caller','label':'sample response','claim_ids':[claim['id']]}]}}
    write(root/'evidence/capture.json',{'records':[record],'baselines':{},'fixture':True})
    store=model.build(root,[proposal],{claim['id']:claim},{})
    model.accept(root,store,verify_claims({claim['id']:claim},root,[record],{}))
    export_index(root/'graph/graph.json',root/'graph/index/graph.kuzu')
    write(root/'receipts/synthetic-ui-only.json',{'synthetic':True,'pipeline_executed':False,'independent_semantic_acceptance':False,'purpose':'Actual UI controls over clearly labelled seeded fixture'})
    job['limitations'].append('Synthetic graph seeded by smoke script; no real extraction or semantic acceptance.')
    jobs.event(data,job,'synthetic-ui-fixture','Synthetic graph fixture seeded for UI controls only; no pipeline acceptance.',0,'blocked')
    return {'job_id':identifier,'synthetic':True,'nodes':2,'flows':2,'claims':1}

if __name__=='__main__': print(json.dumps(main(Path(sys.argv[1]),sys.argv[2])))
