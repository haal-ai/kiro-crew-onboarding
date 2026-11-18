"""Broad subject projections of retained six-month authorship evidence."""
from collections import defaultdict
from .common import read,contained


def subject(area,repository,purposes):
    p=area.casefold();top=p.split('/')[0]
    if top in ('.kiro','.claude','.cursor','.codex') or any(p==prefix or p.startswith(prefix+'/') for prefix in ('.github/skills','.github/instructions','.github/prompts','.github/agents')) or top in ('claude.md','agents.md','gemini.md') or p=='.github/copilot-instructions.md':return 'AI guidance and tooling'
    if top in ('test','tests','testing','regression','__tests__'):return 'Testing and validation'
    if top in ('doc','docs','documentation') or top.startswith('readme') or top in ('changelog.md','contributing.md'):return 'Documentation and onboarding'
    if top in ('.walle','.bms','cmk','cmake','.github','.gitlab','ci','build','deploy','deployment','docker','helm','charts','k8s','kubernetes') or top in ('makefile','cmakelists.txt','dockerfile','jenkinsfile'):return 'Build and deployment'
    return purposes.get(repository) or 'Application work · '+repository.rsplit('/',1)[-1]


def summarize(root,risk):
    purposes={};pointer=root/'outputs/architecture-guide-current.json'
    if pointer.exists():
        guide=read(contained(root,read(pointer)['directory'])/'guide.json')
        purposes={f['repository']:f['title'] for f in guide.get('facts',[]) if f.get('kind')=='purpose' and f.get('usable')}
    groups={}
    for area in risk['areas']:
        title=subject(area['area'],area['repository'],purposes)
        group=groups.setdefault(title,dict(authors=defaultdict(set),areas=[],repositories=set()))
        group['areas'].append(dict(repository=area['repository'],area=area['area']))
        group['repositories'].add(area['repository'])
        for author,uris in area.get('evidence',{}).items():group['authors'][author].update(uris)
    rows=[]
    for title,g in groups.items():
        counts={name:len(uris) for name,uris in g['authors'].items() if uris}
        if not counts:continue
        total=sum(counts.values());leader=sorted(counts,key=lambda n:(-counts[n],n))[0]
        distinct=len(set().union(*g['authors'].values()))
        rows.append(dict(subject=title,dominant_author=leader,dominant_share=counts[leader]/total,authors=counts,author_commit_incidences=total,unique_commits=distinct,limited_activity=distinct<3,repositories=sorted(g['repositories']),areas=g['areas'],evidence={n:sorted(uris) for n,uris in g['authors'].items()}))
    return dict(subjects=sorted(rows,key=lambda r:(-r['dominant_share'],-r['unique_commits'],r['subject'])),subject_method='Broad path-family groups for testing, delivery, documentation and AI guidance; remaining work uses the reviewed repository responsibility, or its repository name when unavailable. This is a code-responsibility grouping, not verified business-domain ownership. Commit URLs are deduplicated per author within each subject. Share is author-commit incidences, not changed lines or effort. Subjects overlap when a commit touches multiple responsibilities.',threshold_percent=70)
