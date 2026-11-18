"""Human review package generated solely from the filtered provisional graph."""
import base64
import html
from pathlib import Path
from urllib.parse import quote
from .common import read,write
from .practices import citation_uri


def esc(value):return html.escape(str(value))
def artifact(job,path):return '/api/apps/onboarding/jobs/'+quote(job['id'],safe='')+'/artifact?path='+quote(path,safe='')

def render(root,job,directory,store,receipt,catalog,issues):
    from .views import generate
    metadata=dict(receipt,validation=None)
    overview=generate(root,kind='overview',lens='BUSINESS',store_path=directory/'graph.json',publication_info=metadata)
    architecture=generate(root,kind='architecture',lens='TECHNICAL',store_path=directory/'graph.json',publication_info=metadata)
    context=Path(root)/overview['output']/'context.svg';image='data:image/svg+xml;base64,'+base64.b64encode(context.read_bytes()).decode()
    prefix=str(directory.relative_to(root));claims=store.meta['claims'];rows=[]
    def links(claim):
        return ' '.join('<a target="_blank" rel="noopener" href="'+esc(s['uri'])+'">'+esc(s.get('path') or ('Captured document v'+str(s['version'])))+'</a>' for s in claim['sources'])
    def paragraph(cid):
        c=claims[cid];origin='CODE' if any(s.get('repository') for s in c['sources']) else 'DOCUMENTATION'
        return '<article><span class="tag">'+origin+' · '+esc(c['status'])+'</span><p>'+esc(c['statement'])+'</p><div class="sources">'+links(c)+'</div><small>'+esc(cid)+'</small></article>'
    from .newcomer import load
    guide=load(root,claims)
    newcomer='<section id="start"><h2>Start here — no domain knowledge needed</h2>'
    if guide:
        write(directory/'newcomer-guide.json',guide)
        newcomer+='<p>This plain-language guide interprets the reviewed sources. It is editorial explanation, not a new independently reviewed finding or proof of live behaviour.</p>'
        for item in guide['sections']:
            newcomer+='<article><h3>'+esc(item['title'])+'</h3><p>'+esc(item['text'])+'</p><details><summary>Evidence behind this explanation</summary>'+''.join(paragraph(cid) for cid in item['claim_ids'])+'</details></article>'
        newcomer+='<h3 id="glossary">Names and abbreviations</h3><p>A role explanation tells you what a name does in the cited example. It does not establish what its letters stand for.</p><dl>'
        for item in guide.get('glossary',[]):
            newcomer+='<dt><b>'+esc(item['title'])+'</b></dt><dd><p>'+esc(item['text'])+'</p><small>'+esc(('Full name: '+item['expansion']) if item.get('expansion') else 'Full name not established by the cited reviewed facts.')+'</small><details><summary>Source facts</summary>'+''.join(paragraph(cid) for cid in item['claim_ids'])+'</details></dd>'
        newcomer+='</dl>'
    else:
        newcomer+='<p>A source-backed plain-language introduction has not been authored for this solution yet. The technical facts below are available, but do not by themselves explain its business purpose or define its abbreviations.</p>'
    newcomer+='</section>'
    primary=store.graphs.get('intended');processes=[]
    if primary is not None:
        for n,d in primary.nodes(data=True):
            if d.get('kind')=='process':processes.append((n,d))
    for n,d in processes[:12]:
        selected=[cid for cid in d.get('claim_ids',[]) if cid in claims]
        rows.append('<details><summary>'+esc(d['label'])+'</summary>'+''.join(paragraph(cid) for cid in selected[:3])+'</details>')
    practices=[];md=['# Code practices catalogue','','PROVISIONAL · v0.1.0 proof of concept. Only independently supported recurring entries are included.','']
    for p in catalog['established']:
        example=p['canonical_example'];code=example.get('excerpt','')
        if not code:
            capture=read(Path(root)/'evidence/capture.json');base=capture['baselines'][example['repository']]
            source=Path(root)/base['local_path']/example['path'];code=''.join(source.read_text().splitlines(keepends=True)[example['line_start']-1:example['line_end']])
        citations=''.join('<li><a target="_blank" rel="noopener" href="'+esc(citation_uri(s))+'">'+esc(s['repository'].split('/')[-1]+' · '+s['path']+':'+str(s['line_start'])+' · '+s['commit'][:12])+'</a></li>' for s in p['sources'])
        explanation=''.join('<p><b>'+esc(label)+':</b> '+esc(p[key])+'</p>' for key,label in [('rationale','Why'),('failure_prevented','Risk prevented'),('exceptions','Exceptions'),('current_assessment','Pinned code today')] if p.get(key))
        if p.get('review_evidence'):
            explanation+='<p><a href="'+esc(p['review_evidence']['uri'])+'">Review reasoning and correction</a> · '+esc(p['review_evidence']['outcome'])+'</p>'
        practices.append('<article><span class="tag">'+esc(p['language']+' / '+p['category']+' / '+p['scope'])+'</span><h3>'+esc(p['rule'])+'</h3><p><b>'+esc(p['currency'])+'</b> · '+esc(p['applicability'])+'</p><pre>'+esc(code)+'</pre><ul>'+citations+'</ul></article>')
        practices[-1]=practices[-1].replace('<pre>',explanation+'<pre>',1)
        md+=['## '+p['language']+' / '+p['category']+' / '+p['scope'],'',p['rule'],'',p['currency']+' · '+p['applicability'],'','```'+p['language'].lower(),code,'```','']
        md += [key.replace('_',' ')+': '+p[key] for key in ('rationale','failure_prevented','exceptions','current_assessment') if p.get(key)]
        if p.get('review_evidence'):md += ['[Review reasoning]('+p['review_evidence']['uri']+')']
        md+=['- ['+s['path']+':'+str(s['line_start'])+']('+citation_uri(s)+')' for s in p['sources']]
    md+=['','Excluded or disputed established entries: '+str(len(catalog['excluded']))+'.','Weak observations: '+str(len(catalog['weak_observations']))+'. They are not rules.']
    (directory/'practices.md').write_text('\n'.join(md)+'\n')
    traces=[link for name in store.names('traceability') for link in store.graphs[name].graph['links'].values()];counts={}
    for link in traces:counts[link['classification']]=counts.get(link['classification'],0)+1
    faqs=[dict(question='What does this solution do?',answer='The expandable process summaries below show documentation-supported capabilities. They preserve each claim’s original conditions and authority.',claim_ids=[cid for n,d in processes[:3] for cid in d.get('claim_ids',[]) if cid in claims][:5]),dict(question='What has code evidence, and what is documentation only?',answer='Each fact is labelled CODE or DOCUMENTATION and retains its exact source links. Documentation does not establish deployed behaviour. Code evidence describes the captured commit, not a running environment.',claim_ids=[]),dict(question='Where do specification and implementation correspond?',answer='The reviewed subset contains '+str(len(traces))+' canonical comparisons: '+', '.join(k+' '+str(v) for k,v in sorted(counts.items()))+'. Omitted comparisons remain unresolved; omission is not proof of absence.',claim_ids=[]),dict(question='Which code practices should an agent follow?',answer=str(len(catalog['established']))+' independently supported recurring entries are available below. Filter by language, repository, applicability and currency before writing or reviewing. Weak or disputed observations are not enforceable rules.',claim_ids=[]),dict(question='What should I avoid assuming?',answer='This is a provisional subset, not a complete onboarding acceptance. '+str(receipt['claims_excluded'])+' claims are excluded. Coverage gaps, review disagreements, attachments and unmaterialized submodules remain recorded. No deployed runtime behaviour is established.',claim_ids=[])]
    if guide:
        faqs[0]=dict(question='What does this system do, in plain language?',answer=guide['sections'][0]['text'],claim_ids=guide['sections'][0]['claim_ids'])
    write(directory/'questions.json',dict(publication_state='provisional',graph_sha256=receipt['graph_sha256'],questions=faqs,comparisons=counts))
    for n,d in ([] if guide else processes[:3]):
        faqs.append(dict(question='What is documented about '+d['label']+'?',answer='These are independently supported documentation claims, with their original restrictions. They do not establish deployed behaviour.',claim_ids=[cid for cid in d.get('claim_ids',[]) if cid in claims][:3]))
    write(directory/'questions.json',dict(publication_state='provisional',graph_sha256=receipt['graph_sha256'],questions=faqs,comparisons=counts))
    faq_html=''.join('<details open><summary>'+esc(q['question'])+'</summary><p>'+esc(q['answer'])+'</p>'+''.join(paragraph(cid) for cid in q['claim_ids'])+'</details>' for q in faqs)
    excluded=''.join('<details><summary>'+esc(i['state']+' · '+i['kind']+' · '+i['id'])+'</summary>'+''.join('<p>'+esc(reason)+'</p>' for reason in i['reasons'])+'</details>' for i in issues['items'][:80])
    title=job['name'].split(' / ')[0];body='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'''+esc(title)+''' · Provisional knowledge</title><style>
:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;background:#0c1524;color:#e7edf6;font:16px/1.65 system-ui,sans-serif}main{max-width:1160px;margin:auto;padding:40px 24px}header{background:linear-gradient(125deg,#19344c,#162338);padding:32px;border:1px solid #36536c;border-radius:22px}h1{font-size:36px;line-height:1.2;margin:12px 0}h2{margin-top:40px;color:#9de6d6}h3{font-size:18px}a{color:#9de6d6;overflow-wrap:anywhere}.tag{font-size:12px;color:#e9c88b;letter-spacing:.04em}nav{display:flex;gap:20px;flex-wrap:wrap;margin:20px 0}.metrics{display:flex;gap:16px;flex-wrap:wrap;margin:24px 0}.metric{flex:1;min-width:170px;background:#17283b;border:1px solid #30465e;border-radius:14px;padding:20px}.metric strong{font-size:30px;display:block;color:#a1e4d8}article,details{background:#142236;border:1px solid #2d4159;border-radius:12px;padding:18px;margin:12px 0}details article{background:#101c2c}summary{cursor:pointer;font-weight:650}small,.muted{color:#9fb0c6}.sources{font-size:13px}.sources a{display:inline-block;margin:0 16px 5px 0}img{background:#f6f9fc;border-radius:14px;width:100%;max-height:620px;object-fit:contain}pre{background:#0b1421;padding:16px;border-radius:10px;overflow:auto;font-size:13px}footer{margin-top:36px;border-top:1px solid #36536c;padding-top:20px;font-size:12px}.warning{border-left:4px solid #d5ae6b;padding:15px;background:#302b25}code{overflow-wrap:anywhere}button{font:inherit}@media(max-width:600px){main{padding:20px 12px}h1{font-size:28px}header{padding:22px}}
</style><main><header><span class="tag">PROVISIONAL · v0.1.0 PROOF OF CONCEPT</span><h1>'''+esc(title)+'''</h1><p>A first usable view of the captured solution, with evidence and explicit limits.</p><p class="warning">This is not full acceptance. Only supported reviewed claims and qualified owned unknowns are included. Disputed and unreviewed material is excluded; topology is incomplete. '''+str(receipt.get('scope_unresolved',0))+''' configured analysis scopes remain unaccepted.</p></header><nav><a href="#overview">Overview</a><a href="#questions">Practical questions</a><a href="#practices">Code practices</a><a href="#gaps">Gaps & disagreements</a></nav><div class="metrics"><div class="metric"><strong>'''+str(receipt['claims_included'])+'''</strong>reviewed claims included</div><div class="metric"><strong>'''+str(receipt['claims_excluded'])+'''</strong>claims excluded</div><div class="metric"><strong>'''+str(len(catalog['established']))+'''</strong>supported practices</div><div class="metric"><strong>'''+str(receipt['disagreements'])+'''</strong>recorded disagreements</div></div><section id="overview"><h2>Solution overview & context</h2><p>The diagram is a bounded view of the reviewed subset, not a full solution DFD. Parallel exchanges are grouped; full flow labels remain in the view provenance.</p><img alt="Provisional context diagram of reviewed objects and data exchanges" src="'''+image+'''"><p><a href="'''+esc(artifact(job,overview['output']+'/document.md'))+'''">Business overview</a> · <a href="'''+esc(artifact(job,architecture['output']+'/document.md'))+'''">Technical architecture</a> · <a href="'''+esc(artifact(job,overview['output']+'/context.mmd'))+'''">Editable Mermaid context</a></p>'''+''.join(rows)+'''</section><section id="questions"><h2>Practical questions</h2>'''+faq_html+'''</section><section id="practices"><h2>Practices catalogue</h2><p>Language → category → scope. Every included rule has a canonical example, three or more pinned references, applicability and a currency flag.</p><p><a href="'''+esc(artifact(job,prefix+'/practices.md'))+'''">Human catalogue</a> · <a href="'''+esc(artifact(job,prefix+'/practices.json'))+'''">Agent-filterable JSON</a></p>'''+(''.join(practices) or '<p>No practice has sufficient independent support for this release.</p>')+'''<details><summary>Weak or disputed observations</summary><p>'''+str(len(catalog['weak_observations']))+' weak observations and '+str(len(catalog['excluded']))+''' excluded entries. They are not established rules.</p></details></section><section id="gaps"><h2>Gaps & disagreements</h2><p>Absence from this subset does not prove absence in the solution. '''+str(len(issues['items']))+''' records need attention. The first 80 are shown here.</p><p><a href="'''+esc(artifact(job,prefix+'/issues.json'))+'''">Complete issues and captured limitations</a></p>'''+excluded+'''</section><footer>Graph snapshot <code>'''+esc(receipt['graph_sha256'])+'''</code><br>Captured source snapshot <code>'''+esc(receipt['source_snapshot_sha256'])+'''</code><br>Review context <code>'''+esc(receipt['decision_context_sha256'])+'''</code><p>Provisional knowledge; scope remains incomplete. Static code evidence does not prove deployment. This v0.1.0 proof of concept needs further work before deployment and maintenance.</p></footer></main></html>'''
    body=body.replace('<nav>', '<nav><a href="#start">Start here</a><a href="#glossary">Glossary</a>',1)
    body=body.replace('three or more pinned references, applicability and a currency flag.', 'pinned code evidence, applicability and a currency flag. Recurring conventions require three examples; review decisions also retain the discussion and verified before/after code.')
    body=body.replace('<section id="overview">',newcomer+'<section id="overview">',1)
    (directory/'report.html').write_text(body)
    write(directory/'views.json',dict(overview=overview,architecture=architecture))
