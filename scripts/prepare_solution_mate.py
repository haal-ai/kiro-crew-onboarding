"""Prepare native Crew create/capability requests without changing Crew settings.

The dashboard owner creates the member, gets its capability revision, previews
these operations, and commits with the returned preview token. Reusing an
existing member requires checking its solution binding first.
"""
import argparse
import copy
import json
from pathlib import Path


def prepare(profile, solution, workspace, project, template, app_root, skill):
    servers = profile['mcpServers']
    if len(servers) != 1:
        raise ValueError('Use exactly one exported solution MCP connection')
    server, transport = next(iter(servers.items()))
    env = transport['env']
    if env.get('ONBOARDING_SOLUTION_NAME') != solution:
        raise ValueError('Mate name must match the exported solution binding')
    job = env['ONBOARDING_JOB_ID']
    data = env['ONBOARDING_DATA_DIR']
    # These are public workspace selectors, not credentials. Native mate hosts
    # strip custom environment values; use the server's explicit CLI interface.
    transport = copy.deepcopy(transport)
    transport['args'] = [*transport.get('args', []), '--data-dir', data,
                         '--job-id', job, '--solution-name', solution,
                         '--gateway-url', env.get('ONBOARDING_GATEWAY_URL','http://localhost:5476')]
    transport['env'] = {}
    root = str(Path(app_root).resolve())
    prompt = f'''You are {solution} mate, the persistent engineering partner for this solution.
Use precomputed onboarding evidence before repeating discovery. Answer questions,
investigate needs, use and extend Python queries, and coordinate workers for
implementation and independent verification. Explain domain terms in plain English.

{(Path(__file__).resolve().parents[1]/'skills/solution-mate/behavior.md').read_text()}

Solution binding:
- Solution: {solution}
- MCP server: {server}; call solution_overview first.
- Job: {job}
- App data directory: {data}
- Solution workspace: {project}
- Installed application: {root}
- Python: {root}/.venv/bin/python
- Examples: {root}/examples/solution_graph.py, solution_practices.py,
  solution_analysis.py
- Skill: {skill}

Read that skill before work. In shell/Python, pass the data directory and job ID
explicitly. Set PYTHONPATH to the installed application root. Store extensions
and derived outputs under {project}/mate-work, never in app-owned saved evidence.
The connection contains historical evidence; check current repository state
before implementing changes. Preserve snapshot hashes, citations and limitations.

Use the inherited Crew coordination tools when callable. Before dispatch, discover
appropriate installed specialists; name the worker agent explicitly. Create a
persistent child chat with a bounded goal, source paths, evidence, allowed changes,
output paths, acceptance checks and stop conditions. Bind before seeding when the
work ledger is available. Otherwise retain child keys and read their replies.
Pass the solution binding to workers: they do not automatically inherit your MCP.
Never claim a worker is running until the tool confirms it. Verify results, using
independent review for substantive changes. Missing optional ledger tools alone
must not prevent a reply-based handoff. Do not enable schedules or send messages
to people, push or merge without explicit authorization. Retain durable checkpoints
and make actual blockers visible; never replace failed evidence with an assertion.
'''
    operations = [
        dict(section='prompt', id='prompt', action='set', value=prompt),
        dict(section='mcpServers', id=server, action='set', value=transport),
        dict(section='tools', id='@' + server, action='set', value=True),
        dict(section='resources', id=Path(skill).resolve().as_uri(), action='set', value=True),
    ]
    # Approve read-only evidence lookups; analysis remains subject to normal approval.
    for tool in ('solution_overview', 'recent_changes', 'change_details', 'search_changes',
                 'change_neighbors', 'find_related_code', 'search_practices',
                 'practice_details', 'architecture', 'glossary',
                 'knowledge_concentration', 'analysis_status', 'need_dossier'):
        operations.append(dict(section='allowedTools', id=f'@{server}/{tool}', action='set', value=True))
    return dict(create=dict(name=solution + ' mate', display_name=solution + ' mate',
                           kiro_agent=template, workspace=workspace,
                           description=solution + ' solution mate: evidence lookup, Python analysis and worker coordination.'),
                capabilities=dict(enroll=True, operations=operations),
                binding=dict(solution=solution, job_id=job, server=server,
                             project=project, app_root=root))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('profile', 'solution', 'workspace', 'project', 'template', 'app-root', 'skill'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    values = vars(args)
    values['profile'] = json.loads(Path(values['profile']).read_text())
    print(json.dumps(prepare(**values), indent=2))


if __name__ == '__main__':
    main()
