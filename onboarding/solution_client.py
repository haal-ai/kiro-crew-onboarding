"""Python access to one saved solution; the MCP server uses this same client."""
import os
from pathlib import Path
from urllib.parse import urlsplit
import networkx as nx
import requests
from . import jobs
from .common import read,digest
from .service import mcp_dispatch
from .data_binding import resolve_data_root, require_unpaused


class SolutionClient:
    def __init__(self,data_dir,job_id,gateway_url='http://localhost:5476',solution_name=''):
        self.data=resolve_data_root(data_dir);self.job_id=job_id
        self.app_root=Path(__file__).resolve().parents[1]
        self.binding_root,self.job=jobs.job_root(self.data,job_id)
        self.name=solution_name or self.job['name'];self.gateway=gateway_url.rstrip('/')
        u=urlsplit(self.gateway)
        if u.scheme not in ('http','https') or u.hostname not in ('localhost','127.0.0.1','::1') or u.username or u.password or u.query or u.fragment or u.path not in ('','/'):
            raise ValueError('Use the local Crew gateway origin')

    @property
    def root(self):return jobs.knowledge_root(self.data,self.job_id)[0]

    @classmethod
    def from_environment(cls):
        app=Path(__file__).resolve().parents[1]
        return cls(os.environ.get('ONBOARDING_DATA_DIR',app/'data'),os.environ['ONBOARDING_JOB_ID'],os.environ.get('ONBOARDING_GATEWAY_URL','http://localhost:5476'),os.environ.get('ONBOARDING_SOLUTION_NAME',''))

    def query(self,name,**arguments):
        return mcp_dispatch(name,dict(arguments,job_id=self.job_id),self.data)

    def overview(self):
        coverage=self.query('history_coverage')
        from .change_enrichment import enrich
        changes=enrich(self.root)
        from .dfd_access import status
        _,job=jobs.knowledge_root(self.data,self.job_id);dfd=status(self.root,job)
        return dict(solution=self.name,job_id=self.job_id,boundary=job['boundary'],coverage=coverage,code_dfd=dfd,change_enrichment=dict(counts=changes['counts'],enrichment_sha256=changes['input_sha256'],method=changes['method']),available=dict(practices=(self.root/'outputs/practices-current.json').exists(),architecture=(self.root/'outputs/architecture-guide-current.json').exists(),code_dfd=dfd['available'],glossary=(self.root/'outputs/glossary.json').exists()),analysis='analyze_need launches app-owned analysis; poll analysis_status with its request ID. find_related_code only reads saved history.')

    def history_graph(self):
        """Independent frozen NetworkX copy plus its authoritative snapshot hash."""
        require_unpaused()
        path=self.root/'history/need-change.json';content=path.read_bytes()
        import json
        graph=nx.node_link_graph(json.loads(content),edges='edges')
        from .change_enrichment import enrich
        enrichment=enrich(self.root,graph,digest(content))
        for identity,attributes in enrichment['changes'].items():graph.nodes[identity].update(attributes)
        graph.graph.update(enrichment_sha256=enrichment['input_sha256'],enrichment_method=enrichment['method'])
        return nx.freeze(graph),digest(content)

    def code_dfd(self,repository='',node_id='',depth=1,limit=50):
        """Read enabled code DFDs with scoped flows, evidence and saved progress."""
        return self.query('code_architecture',view='dfd',repository=repository,node_id=node_id,depth=depth,limit=limit)

    def code_dfd_graph(self):
        """Independent frozen full graph for custom traversal; requires opt-in and publication."""
        require_unpaused()
        from .dfd_access import status
        from .common import contained
        root,job=jobs.knowledge_root(self.data,self.job_id);state=status(root,job)
        if not state['available']:raise ValueError('No enabled published code DFD; inspect architecture view dfd-status')
        content=(contained(root,state['publication']['directory'])/'architecture.json').read_bytes()
        import json
        from .knowledge_review import graph as reviewed_graph
        graph=nx.node_link_graph(reviewed_graph(root,json.loads(content)),edges='edges')
        graph.graph['dfd_status']=state
        return nx.freeze(graph),digest(content)

    def assess_change(self,change_id,evidence_sha256,change_type,summary,rationale,citations):
        require_unpaused()
        from .change_enrichment import save_assessment
        return save_assessment(self.root,change_id,evidence_sha256,change_type,summary,rationale,citations)

    def practice_search(self,text='',language='',category='',repository='',limit=10):
        saved=self.query('practices',language=language,category=category,repository=repository)
        entries=[e for e in saved['result']['established'] if text.casefold() in ' '.join(str(e.get(k,'')) for k in ('rule','applicability','rationale','category')).casefold()]
        return dict(job_id=self.job_id,snapshot_sha256=saved['snapshot_sha256'],human_review_revision=saved.get('human_review_revision',0),total=len(entries),practices=[{k:e.get(k) for k in ('id','rule','language','category','repository','applicability','rationale','limitations','currency','evidence_count','human_review','review_status')} for e in entries[:max(1,min(int(limit),50))]],gaps=saved['result'].get('gaps',[]))

    def practice_details(self,practice_id):
        saved=self.query('practices')
        entry=next((e for e in saved['result']['established'] if e['id']==practice_id),None)
        if entry is None:raise ValueError('Unknown practice ID for this solution')
        return dict(job_id=self.job_id,snapshot_sha256=saved['snapshot_sha256'],human_review_revision=saved.get('human_review_revision',0),practice=entry)

    def concentration(self,threshold_percent=70,include_sparse=False):
        if not 0<=threshold_percent<=100:raise ValueError('Threshold must be 0–100')
        saved=self.query('knowledge_risk');result=saved['result']
        return dict(job_id=self.job_id,snapshot_sha256=saved['snapshot_sha256'],window=result['window'],method=result['subject_method'],subjects=[{k:v for k,v in r.items() if k not in ('evidence','areas')} for r in result['subjects'] if r['dominant_share']*100>threshold_percent and (include_sparse or not r['limited_activity'])])

    def _gateway(self,operation,**arguments):
        """Native app-secret exchange; no dashboard credential or credential export."""
        require_unpaused()
        from .agent_access import credential_path
        secret=self.app_root/'.app_secret';scope=credential_path(self.binding_root)
        if not secret.is_file() or not scope.is_file():raise RuntimeError('Export Agent access from the enabled installed app first')
        with requests.Session() as session:
            session.trust_env=False
            exchanged=session.post(self.gateway+'/api/apps/onboarding/token',headers={'X-App-Secret':secret.read_text().strip(),'Origin':self.gateway},timeout=30,allow_redirects=False)
            if exchanged.status_code!=200:raise RuntimeError('Native app authentication failed (HTTP '+str(exchanged.status_code)+')')
            token=exchanged.json().get('token')
            if not isinstance(token,str) or not token:raise RuntimeError('Native app authentication returned no token')
            port=urlsplit(self.gateway).port or (443 if self.gateway.startswith('https:') else 80)
            response=session.post(self.gateway+'/api/apps/onboarding/jobs/'+self.job_id+'/agent',headers={'Origin':self.gateway,'Cookie':'mc_token_'+str(port)+'='+token,'X-Onboarding-Solution-Key':scope.read_text().strip()},json=dict(operation=operation,**arguments),timeout=60,allow_redirects=False)
            if response.status_code not in (200,202):
                try:message=response.json().get('error','Agent request refused')
                except ValueError:message='Agent request refused'
                raise RuntimeError(str(message)+' (HTTP '+str(response.status_code)+')')
            return response.json()

    def analyze_need(self,text,kind='text',fictitious=False,spec_check=False):
        return self._gateway('analyze_need',text=text,kind=kind,fictitious=fictitious,spec_check=spec_check)

    def analysis_status(self,request_id):return self._gateway('analysis_status',request_id=request_id)
