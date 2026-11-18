"""Conservative deterministic triage; ambiguity remains a targeted LLM task."""
import re
import json
from .common import contained
TYPES={'specification':r'\b(specification|requirement|functional spec)\b','design':r'\b(design|architecture)\b','meeting-note':r'\b(meeting|minutes|standup)\b','how-to':r'\b(how.to|tutorial|guide)\b','troubleshooting':r'\b(troubleshoot|incident|debug)\b','runbook':r'\b(runbook|operational procedure)\b','PI-status':r'\b(pi status|sprint|iteration status)\b','admin':r'\b(admin|team roster|vacation)\b','archived':r'\b(archived|superseded|obsolete)\b','index':r'\b(index|contents|home page)\b'}

def classify(record,root):
    text=contained(root,record['local_path']).read_text(errors='replace')
    signals=' '.join([record.get('title',''),str(record.get('labels',[])),str(record.get('ancestors',[]))])
    hits=[k for k,p in TYPES.items() if re.search(p,signals,re.I)]
    kind=hits[0] if len(hits)==1 else 'unresolved'
    try:
        captured=json.loads(text)
    except ValueError:
        captured={}
    archived=bool(re.search(r'\b(archived|superseded|obsolete)\b',signals,re.I)) or (isinstance(captured,dict) and captured.get('status')=='archived')
    return dict(record,triage={'type':kind,'reason':'title/label/ancestor signals: '+', '.join(hits) if hits else 'No decisive deterministic type signal','uncertainty':len(hits)!=1,'authority':'candidate-specification' if kind=='specification' else 'supporting-context','freshness':record.get('modified_at','unknown'),'archived':archived,'body_signals':re.findall(r'\b(?:WIP|outdated|superseded)\b',text[:20000],re.I),'llm_required':len(hits)!=1})
