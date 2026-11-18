"""Optional bounded document positions; never starts whole-solution reconciliation."""
import copy
import json
from pathlib import Path
from bs4 import BeautifulSoup
from .common import contained,digest,read
from .history_tools import tokens

COMPARISON={'code_position':'scoped code statement or explicit unknown','code_evidence_ids':['provided code evidence ID'],'document_position':'separate document statement or explicit unknown','document_evidence_ids':['provided documentation/Jira evidence ID'],'classification':'aligned|divergent|unknown','reason':'preserved authority, uncertainty and conditions','owner':'solution-owner','human_review':True}


def select(root,capture,text):
    terms=tokens(text);ranked=[]
    supplemental=root/'evidence/supplemental-sources.json'
    records=capture['records']+(read(supplemental)['records'] if supplemental.exists() else [])
    for record in records:
        if record.get('source_type') not in ('confluence','html','local'):continue
        raw=contained(root,record['local_path']).read_bytes()
        if digest(raw)!=record['sha256']:raise ValueError('Specification capture changed')
        value=None
        try:
            value=json.loads(raw);body=value.get('body',{}).get('storage',{}).get('value','')
        except (ValueError,AttributeError):body=raw.decode(errors='replace')
        body_object=value.get('body') if isinstance(value,dict) else None
        exported_page=isinstance(body_object,dict) and isinstance(body_object.get('storage'),dict)
        if record.get('source_type')=='local' and Path(record.get('source_path') or record.get('title','')).suffix.lower() not in ('.md','.rst','.txt','.html','.htm') and not exported_page:continue
        title=tokens(record.get('title',''));body_terms=tokens(BeautifulSoup(body,'html.parser').get_text(' '))
        score=3*len(terms&title)+len(terms&body_terms)
        if score:ranked.append((score,record,body))
    ranked.sort(key=lambda item:(-item[0],item[1]['sha256']));evidence={}
    for _,record,body in ranked[:8]:
        evidence['document:'+record['sha256']]=dict(provenance='document-position',uri=record['uri'],source=record,raw_storage=body[:40000],truncated=len(body)>40000,authority='Captured documentation, not automatically an authoritative specification. Preserve dates, proposals, warnings and solution relevance.')
    gaps=[] if evidence else [dict(owner='solution-owner',reason='Specification counter-check requested, but no relevant accessible captured documentation was found. This is not evidence of agreement or absence.',next_evidence='Restore documentation access or supply a relevant specification entry point.')]
    return evidence,gaps


def assess(values,evidence):
    if not isinstance(values,list):raise ValueError('Specification comparisons must be a list')
    result=[]
    for original in values:
        if not isinstance(original,dict):raise ValueError('Invalid comparison envelope')
        value=copy.deepcopy(original)
        try:
            if value.get('classification') not in ('aligned','divergent','unknown') or value.get('human_review') is not True or not value.get('reason') or not value.get('owner'):raise ValueError('Comparison requires classification, reason, owner and human review')
            for side,kinds in [('code',{'code-observation'}),('document',{'document-position','jira-requirement'})]:
                ids=value.get(side+'_evidence_ids')
                if not isinstance(ids,list) or any(not isinstance(i,str) or i not in evidence or evidence[i]['provenance'] not in kinds for i in ids):raise ValueError('Wrong '+side+' evidence authority')
                if not isinstance(value.get(side+'_position'),str):raise ValueError('Separate positions must be text')
                if value['classification']!='unknown' and (not ids or not value[side+'_position']):raise ValueError('Alignment/divergence requires both cited positions')
            value['source_check_passed']=True
        except (ValueError,KeyError,TypeError) as exc:value.update(source_check_passed=False,source_check_error=str(exc))
        result.append(value)
    return result
