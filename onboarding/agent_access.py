"""Solution-bound local agent credentials and analysis receipts."""
import hmac
import os
from pathlib import Path
import re
import secrets
import shutil
import uuid
import zipfile
from . import jobs
from .data_binding import is_adopted_workspace, require_unpaused
from .common import read,write,now


def credential_path(root):return root/'control'/('current-agent-access.token' if is_adopted_workspace(root) else 'agent-access.token')

def export_folder(root):return root/'outputs'/('agent-access-current' if is_adopted_workspace(root) else 'agent-access')


def info(data,job_id):
    root,_=jobs.job_root(data,job_id);path=export_folder(root)/'access.json'
    return dict(exported=True,**read(path)) if path.exists() else dict(exported=False)


def authorize(data,job_id,token):
    root,_=jobs.job_root(data,job_id);path=credential_path(root)
    return path.is_file() and bool(token) and hmac.compare_digest(path.read_text().strip(),token)


def request_path(root,request_id):
    if not re.fullmatch('[a-f0-9]{32}',request_id):raise ValueError('Invalid analysis request ID')
    return root/'control/agent-analyses'/(request_id+'.json')


def create_request(data,job_id,body):
    root,job=jobs.job_root(data,job_id)
    if not (root/'history/need-change.json').is_file():raise ValueError('Index project activity before requesting need analysis')
    text=body.get('text');kind=body.get('kind','text')
    if not isinstance(text,str) or not text.strip() or len(text)>60000:raise ValueError('Supply a need of one to 60,000 characters')
    if kind not in ('text','jira','upload'):raise ValueError('Use text, upload or jira input')
    if any(type(body.get(key,False)) is not bool for key in ('fictitious','spec_check')):raise ValueError('Analysis flags must be booleans')
    payload=dict(text=text.strip(),kind=kind,fictitious=bool(body.get('fictitious',False)),spec_check=bool(body.get('spec_check',False)))
    request_id=uuid.uuid4().hex
    value=dict(request_id=request_id,job_id=job_id,phase='capturing-evidence',created_at=now(),input=payload)
    write(request_path(root,request_id),value)
    return value


def finish_request(data,job_id,request_id,state):
    root,_=jobs.job_root(data,job_id);path=request_path(root,request_id);value=read(path)
    value.update(state,updated_at=now());write(path,value);return value


def resume_input(data,job_id,request_id):
    root,_=jobs.job_root(data,job_id);value=read(request_path(root,request_id))
    if value['phase'] in ('completed','blocked'):raise ValueError('Analysis request is already finished')
    return value['input']


def status(data,job_id,request_id,active=False):
    root,_=jobs.job_root(data,job_id);value=read(request_path(root,request_id))
    if value['phase'] not in ('completed','blocked'):
        if not active:value.update(phase='interrupted',error='Analysis is no longer active. Submit the same need to resume its saved work.')
        else:
            live=root/'control/v2-need-status.json'
            if live.exists():value['phase']=read(live).get('phase',value['phase'])
    # The receipt binds the result to this request even after a different need starts.
    value.pop('input',None)
    return value


def export(data,job_id,gateway_url,solution_name=''):
    require_unpaused()
    from urllib.parse import urlsplit
    parsed=urlsplit(gateway_url)
    if parsed.scheme not in ('http','https') or parsed.hostname not in ('localhost','127.0.0.1','::1') or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('','/'):
        raise ValueError('Agent analysis currently uses the local Crew gateway origin')
    root,job=jobs.job_root(data,job_id);app=Path(__file__).resolve().parents[1]
    if not (root/'history/need-change.json').is_file():raise ValueError('Index project activity before exporting agent access')
    name=(solution_name or job['name'].split('·')[0]).strip()
    if not name or len(name)>100:raise ValueError('Use a solution name of 1–100 characters')
    server=re.sub('[^a-z0-9]+','-',name.casefold()).strip('-') or 'solution'
    server=server+'-'+job_id[-6:]
    token=credential_path(root);token.parent.mkdir(parents=True,exist_ok=True)
    try:
        with token.open('x') as stream:stream.write(secrets.token_urlsafe(36))
    except FileExistsError:pass
    os.chmod(token,0o600)
    folder=export_folder(root);folder.mkdir(parents=True,exist_ok=True)
    env=dict(ONBOARDING_DATA_DIR=str(Path(data).resolve()),ONBOARDING_JOB_ID=job_id,ONBOARDING_SOLUTION_NAME=name,ONBOARDING_GATEWAY_URL=gateway_url.rstrip('/'))
    # The credential value is never exported. The server reads its app-owned token file locally.
    profile={'mcpServers':{server:dict(command='bash',args=[str(app/'scripts/solution-mcp.sh')],env=env)}}
    write(folder/'mcp.json',profile)
    for filename in ('solution_graph.py','solution_practices.py','solution_analysis.py','solution_changes.py'):
        shutil.copyfile(app/'examples'/filename,folder/filename)
    instructions=f'''# {name}: agent access

Import `mcp.json` into your MCP client. The connection `{server}` is bound to
workspace `{job_id}`; tools do not accept a different workspace ID.

Start with `solution_overview`, then search changes, inspect graph neighbors,
read practices and architecture, and check source evidence and scope limits.
`solution_overview.code_dfd` reports optional code DFD availability and saved
progress. Use `architecture(view="dfd-status")`, then `view="dfd"` with optional
repository or node_id/depth/limit filters. Disabled, pending and blocked states
remain explicit. Flows retain pinned code evidence and unresolved connections;
activity associations and repository dependencies are not data exchanges.
`recent_changes` supports change types and inclusive date bounds. A typed query
does not establish that newer unknown changes are not fixes. Use `change_details`
to inspect captured ticket/PR evidence and paginated patch fragments. After
inspection, `record_change_assessment` saves a cited interpretation in derived
app data. It requires exact patch quotations and the evidence hash, never edits
the raw graph, and never implies independent verification or deployment.
`analyze_need` starts the installed app's independently reviewed workflow and
returns a request ID. Poll `analysis_status`; use `need_dossier` once complete.
Only this analysis action performs fresh source reads. Recording a change
assessment writes a bounded derived annotation using existing captured evidence.

The app must be enabled for analysis. Read tools use saved local knowledge.
Analysis authorization is a local per-workspace credential stored outside this
export. Do not share the token file. This profile and its absolute paths are for
this machine. It does not contain dashboard cookies or credentials.

## Python examples beyond the bounded MCP tools

Use the installed app interpreter and add the app root to PYTHONPATH:

    PYTHONPATH="{app}" "{app}/.venv/bin/python" "{folder}/solution_graph.py" --data-dir "{Path(data).resolve()}" --job-id {job_id}

The other scripts use the same arguments. `solution_analysis.py` additionally
requires `--text` to start an analysis; without it, it only explains usage.
`--request-id` polls a previously started analysis. See each script's `--help`.
`solution_graph.py --code-dfd` reads the enabled published diagram. Python
`code_dfd_graph()` returns its complete frozen graph and snapshot hash;
`code_dfd()` provides the same bounded queries as the solution MCP.
`solution_changes.py` filters by `--change-type`, `--since` and `--until`, reads
patches with `--change-id`, and records an explicit `--assessment` JSON file.
`assess_change` fields are change_id, evidence_sha256, change_type, summary,
rationale and citations (source_id/quote pairs from change_details).

`SolutionClient` in `onboarding.solution_client` exposes saved history queries,
practices, concentration and architecture, plus read-only NetworkX access for
custom traversals. Graph confidence is historical overlap, not causality.
Use snapshot hashes and pinned revisions when reusing answers. These examples
do not change the graph or write to product repositories.
'''
    (folder/'README.md').write_text(instructions)
    with zipfile.ZipFile(folder/'python-examples.zip','w',zipfile.ZIP_DEFLATED) as archive:
        for name_ in ('README.md','solution_graph.py','solution_practices.py','solution_analysis.py','solution_changes.py'):archive.write(folder/name_,name_)
    result=dict(solution=name,server_name=server,job_id=job_id,directory=str(folder.relative_to(root)),tools=['solution_overview','recent_changes','change_details','record_change_assessment','search_changes','change_neighbors','find_related_code','search_practices','practice_details','architecture','glossary','knowledge_concentration','analyze_need','analysis_status','need_dossier'])
    write(folder/'access.json',result)
    return result
