import copy
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from jsonschema import validate
from onboarding import jobs
from onboarding.analysis_contract import contract
from onboarding.coverage_inventory import build, validate_dispositions
from onboarding.common import write, digest


class CoverageContractTests(unittest.TestCase):
    def fixture(self, root):
        tree=root/'repos/source';tree.mkdir(parents=True)
        def git(*args):
            return subprocess.run(['git','-C',str(tree),*args],check=True,capture_output=True,text=True).stdout.strip()
        git('init','--quiet');git('config','user.email','fixture@example.invalid');git('config','user.name','Fixture')
        (tree/'producer.cpp').write_text('void produce() { sendCollateralCall(session, payload); }\n')
        (tree/'README.md').write_text('Context\n')
        git('add','producer.cpp','README.md');git('commit','--quiet','-m','Pinned fixture');commit=git('rev-parse','HEAD')
        raw=root/'evidence/raw/doc';raw.parent.mkdir(parents=True);raw.write_text('Authority is unresolved.\n')
        rec=dict(source_id='docs',uri='local:doc',version='1',local_path='evidence/raw/doc',sha256=digest(raw.read_bytes()))
        write(root/'evidence/capture.json',dict(records=[rec],baselines={'local:repository':dict(source_id='code',commit=commit,local_path='repos/source')}))
        write(root/'evidence/shards/intended_1.json',[rec])
        write(root/'control/job.json',{'boundary':'Configured application'})
        write(root/'control/extraction-tasks.json',[dict(name='repo_1',inputs=[str(tree)]),dict(name='intended_1',inputs=[str(root/'evidence/shards/intended_1.json')])])
        write(root/'graph/candidate.json',{'claims':{}})
        return tree

    def test_inventory_is_fixed_when_graph_changes_and_citations_do_not_close_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.fixture(root);a=build(root)
            write(root/'graph/candidate.json',{'claims':{'code-claim':dict(sources=[dict(source_id='code',version=a['entries'][1]['version'],path='README.md')])}})
            b=build(root)
            self.assertEqual(a['inventory_sha256'],b['inventory_sha256'])
            self.assertEqual(3,len(a['entries']));self.assertTrue(all(e['owners'] for e in a['entries']))
            self.assertFalse(validate_dispositions(b,[],{})['passed'])
            self.assertEqual(len(b['units']),len(validate_dispositions(b,[],{})['pending']))

    def test_changed_pinned_source_is_not_silently_inventoried(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);tree=self.fixture(root);(tree/'producer.cpp').write_text('changed')
            with self.assertRaisesRegex(ValueError,'Pinned file changed'):build(root)

    def test_disposition_cannot_claim_unrelated_evidence_or_fake_graph_objects(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.fixture(root);inv=build(root);u=inv['units'][0];entry=next(e for e in inv['entries'] if e['id']==u['entry_id'])
            row=dict(unit_id=u['id'],inventory_sha256=inv['inventory_sha256'],disposition='modeled',reason='Modeled boundary',evidence=dict(content_sha256=entry['content_sha256'],chunk_sha256=u['chunk_sha256']),claim_ids=['claim'],graph_refs=['graph:process'])
            claims={'claim':dict(sources=[dict(source_id=entry['source_id'],version=entry['version'],uri=entry['locator'])])}
            with self.assertRaisesRegex(ValueError,'real graph objects'):validate_dispositions(inv,[row],claims)
            row['evidence']['chunk_sha256']='bad'
            with self.assertRaisesRegex(ValueError,'exact pinned unit'):validate_dispositions(inv,[row],claims,['graph:process'])

    def test_extraction_and_review_receive_the_same_explicit_per_kind_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            task=jobs.task(Path(tmp),'fixture','Review exact local evidence',[],'fixture.json',{})
            self.assertEqual(contract(),task['analysis_contract'])
            self.assertIn('optional',task['analysis_contract']['primary_authority']['uncertainty_field'])
            self.assertIn('uncertainty:true',task['analysis_contract']['comparison_authority'])

    def test_real_retained_primary_uncertainty_counterexamples_follow_actual_schema(self):
        proof=Path(os.environ.get('ONBOARDING_PILOT_PROOF', str(Path(__file__).resolve().parents[1]/'proof/pilot-convergence-diagnosis.json')))
        if not proof.exists():self.skipTest('Local pilot evidence is not part of generic package')
        examples=json.loads(proof.read_text())['contract_counterexamples']
        self.assertGreaterEqual(len(examples),3)
        for item in examples:
            claim=dict(id=item['id'],owner='source-owner',status=item['status'],statement=item['statement'],sources=[])
            # Evidence objects here test schema representation, not semantic acceptance.
            if item['status'] in ('supported','accepted'):
                claim['sources']=[dict(source_id='capture',uri='local:evidence',version='1',locator='warning',retrieved_at='2026-10-16T09:12:09Z')]
            validate(claim,contract()['claim_schema'])
            self.assertTrue(all(s['excerpt_present'] for s in item['sources']))


class CapturedLimitTests(unittest.TestCase):
    def test_unavailable_gitlink_is_visible_but_not_a_repairable_local_gap(self):
        inv={'inventory_sha256':'inventory','entries':[{'id':'entry','content_sha256':None,'limitation':'pinned-gitlink-not-materialized','git_mode':'160000','blob':'pinned-commit'}],'units':[{'id':'unit','entry_id':'entry','chunk_sha256':None}]}
        row=dict(unit_id='unit',inventory_sha256='inventory',disposition='captured-limitation',reason='Pinned submodule content was not materialized; implementation remains unknown',evidence={'content_sha256':None,'chunk_sha256':None,'git_blob':'pinned-commit'},owner='solution-owner',next_evidence='Capture the pinned submodule implementation in a separately authorized source extension')
        result=validate_dispositions(inv,[row],{})
        self.assertTrue(result['passed']);self.assertEqual([row],result['captured_limitations'])
        self.assertEqual('independent review still required',result['semantic_acceptance'])
        row['disposition']='owned-gap'
        self.assertFalse(validate_dispositions(inv,[row],{})['passed'])

    def test_available_binary_and_wrong_gitlink_cannot_be_excused(self):
        for limitation,mode,blob in [('non-text-content-requires-explicit-disposition','100644','pinned-commit'),('pinned-gitlink-not-materialized','160000','wrong-commit')]:
            inv={'inventory_sha256':'inventory','entries':[{'id':'entry','content_sha256':None,'limitation':limitation,'git_mode':mode,'blob':blob}],'units':[{'id':'unit','entry_id':'entry','chunk_sha256':None}]}
            row=dict(unit_id='unit',inventory_sha256='inventory',disposition='captured-limitation',reason='Limit',evidence={'content_sha256':None,'chunk_sha256':None,'git_blob':'pinned-commit'},owner='solution-owner',next_evidence='Retrieve content')
            with self.assertRaisesRegex(ValueError,'unavailable pinned gitlink'):validate_dispositions(inv,[row],{})


class PinnedSignalTests(unittest.TestCase):
    def test_scan_retains_declarations_and_does_not_credit_coverage(self):
        from onboarding.coverage_inventory import signal_inventory
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);raw=b'void publish(Payload);\nif (eligible) publish(payload);\n'
            (root/'producer.cpp').write_bytes(raw)
            inv=dict(inventory_sha256='fixed',entries=[dict(id='entry',kind='code',path='producer.cpp',locator='producer.cpp',source_id='source',version='pinned',content_sha256=digest(raw))],units=[dict(id='unit',entry_id='entry',line_start=1,line_end=2)],citation_map={'entry':['existing-claim']})
            result=signal_inventory(root,inv,['publish'])
            self.assertEqual(2,len(result['signals']));self.assertEqual(1,result['signal_files']);self.assertFalse(result['semantic_complete'])
            self.assertEqual(['unit'],result['signals'][1]['unit_ids'])
            (root/'producer.cpp').write_text('Changed')
            with self.assertRaisesRegex(ValueError,'source changed'):signal_inventory(root,inv,['publish'])


class SameBaselineSupplementTests(unittest.TestCase):
    def test_new_local_citation_is_pinned_without_rewriting_native_inputs(self):
        from onboarding.convergence import verify_supplement
        from onboarding.common import read
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);tree=CoverageContractTests.fixture(self,root);cap=read(root/'evidence/capture.json');baseline=cap['baselines']['local:repository']
            packet={'capture_sha256':digest((root/'evidence/capture.json').read_bytes()),'claims':{'claim':{'sources':[{'source_id':'code'}]}}}
            citation=dict(source_id='code',version=baseline['commit'],path='producer.cpp',line_start=1,line_end=1,excerpt='sendCollateralCall(session, payload)',retrieved_at='2026-10-16T00:00:00Z')
            row=dict(key='claim:claim',decision='substantive',proposed_claim_update={'id':'claim','sources':[citation]})
            evidence=dict(path=str(tree/'producer.cpp'),excerpt='sendCollateralCall(session, payload)')
            result=verify_supplement(root,packet,row,evidence)
            self.assertEqual(baseline['commit'],result['commit']);self.assertFalse(result['semantic_acceptance'])
            evidence['excerpt']='Invented result'
            with self.assertRaisesRegex(ValueError,'exact cited pinned range'):verify_supplement(root,packet,row,evidence)
            evidence['excerpt']=citation['excerpt'];packet['claims']['claim']['sources']=[{'source_id':'another-repository'}]
            with self.assertRaisesRegex(ValueError,'same-baseline'):verify_supplement(root,packet,row,evidence)
            packet['claims']['claim']['sources']=[{'source_id':'code'}];(tree/'producer.cpp').write_text('changed')
            with self.assertRaisesRegex(ValueError,'pinned Git blob'):verify_supplement(root,packet,row,evidence)


class StructuralCitationTests(unittest.TestCase):
    def test_gitlink_provenance_is_not_treated_as_implementation(self):
        from onboarding.common import read
        from onboarding.evidence import verify_source
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);tree=CoverageContractTests.fixture(self,root);cap=read(root/'evidence/capture.json');old=cap['baselines']['local:repository']['commit']
            def git(*args):return subprocess.run(['git','-C',str(tree),*args],check=True,capture_output=True,text=True).stdout.strip()
            git('update-index','--add','--cacheinfo','160000,'+old+',config');git('commit','--quiet','-m','Pinned gitlink')
            commit=git('rev-parse','HEAD');cap['baselines']['local:repository']['commit']=commit
            citation=dict(source_id='code',repository='local:repository',commit=commit,version=commit,path='config',uri='local:repository/tree/'+commit+'/config',excerpt='160000 commit '+old+'\tconfig')
            result=verify_source(citation,root,cap['records'],cap['baselines'])
            self.assertEqual('git-tree-entry',result['evidence_kind']);self.assertEqual(old,result['git_object_sha'])
            from onboarding.model import build,descriptor
            citation.update(locator='Pinned tree entry config',retrieved_at='2026-10-16T00:00:00Z')
            claim=dict(id='tree-claim',statement='Pinned configuration gitlink; implementation remains uninspected',status='supported',owner='solution-owner',sources=[citation])
            proposal=dict(descriptor=descriptor('fixture',orphan_allowlist={'fixture:node':'Structural repository context only'}),document=dict(nodes=[dict(id='node',kind='entity',label='Pinned tree context',status='supported',claim_ids=['tree-claim'])],edges=[]))
            store=build(root,[proposal],{'tree-claim':claim},cap['baselines'])
            self.assertTrue(store.verify()['passed']);self.assertFalse((root/'graph/graph.json').exists())
            for changed in ({'excerpt':'160000 commit '+'0'*40+'\tconfig'},{'source_id':'unrelated'},{'path':'producer.cpp','uri':'local:repository/tree/'+commit+'/producer.cpp'}):
                with self.assertRaises(ValueError):verify_source(dict(citation,**changed),root,cap['records'],cap['baselines'])


class CompleteTreeCitationTests(unittest.TestCase):
    def test_inventory_requires_every_pinned_entry_and_binds_capture_identity(self):
        from onboarding.common import read
        from onboarding.evidence import verify_source
        from onboarding.source_binding import bind
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);tree=CoverageContractTests.fixture(self,root);cap=read(root/'evidence/capture.json');commit=cap['baselines']['local:repository']['commit']
            text=subprocess.run(['git','-C',str(tree),'ls-tree','-r',commit],check=True,capture_output=True,text=True).stdout.rstrip('\n')
            citation=dict(source_id='code',version=commit,uri='local:repository/tree/'+commit,locator='Complete pinned tree',retrieved_at='2026-10-16T00:00:00Z',excerpt=text)
            self.assertEqual(2,verify_source(citation,root,cap['records'],cap['baselines'])['entry_count'])
            bound,_=bind(root,{'sources':[citation]},cap);self.assertEqual(commit,bound['sources'][0]['commit'])
            for changed in ({'excerpt':text.splitlines()[0]},{'repository':'unrelated'},{'commit':'0'*40}):
                with self.assertRaises(ValueError):verify_source(dict(citation,**changed),root,cap['records'],cap['baselines'])


class SupplementalRangeSelectionTests(unittest.TestCase):
    def test_checks_all_ranges_in_the_same_pinned_file(self):
        from onboarding.common import read
        from onboarding.convergence import verify_supplement
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);tree=CoverageContractTests.fixture(self,root)
            (tree/'producer.cpp').write_text('// Context\nvoid produce() { sendCollateralCall(session, payload); }\n')
            def git(*args):return subprocess.run(['git','-C',str(tree),*args],check=True,capture_output=True,text=True).stdout.strip()
            git('add','producer.cpp');git('commit','--quiet','-m','Two source ranges');commit=git('rev-parse','HEAD')
            cap=read(root/'evidence/capture.json');cap['baselines']['local:repository']['commit']=commit;write(root/'evidence/capture.json',cap)
            packet=dict(capture_sha256=digest((root/'evidence/capture.json').read_bytes()),claims={'claim':{'sources':[{'source_id':'code'}]}})
            sources=[dict(source_id='code',version=commit,path='producer.cpp',line_start=n,line_end=n,excerpt=text,retrieved_at='2026-10-16T00:00:00Z') for n,text in [(1,'// Context'),(2,'sendCollateralCall(session, payload)')]]
            row=dict(key='claim:claim',decision='substantive',proposed_claim_update={'id':'claim','sources':sources})
            result=verify_supplement(root,packet,row,dict(path=str(tree/'producer.cpp'),excerpt='sendCollateralCall(session, payload)'))
            self.assertEqual(2,result['line_start'])
