import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding import delta_review, jobs, review
from onboarding.common import write, digest


class CorrectionReviewTests(unittest.TestCase):
    def fixture(self, root):
        write(root/'graph/candidate.json',{'claims':{'claim':{'statement':'Retain condition'}}})
        source=root/'source.txt';source.write_text('Eligible input produces payload; failures remain unknown.')
        packet=root/'packet.json';signature=digest((root/'graph/candidate.json').read_bytes())
        write(packet,dict(items=[dict(id='claim',after={'statement':'Eligible input produces payload'},evidence_paths=[str(source)],author_task={'name':'author'},author_transport={'spawn_id':'author'})]))
        output=root/'result.json'
        row=dict(id='claim',verdict='supported',preservation='preserved',reason='Eligibility and failure limits retained',evidence=[dict(path=str(source),locator='line 1',excerpt='Eligible input produces payload')])
        write(output,dict(snapshot_sha256=signature,reviews=[row]))
        task=dict(name='review',output=str(output),inputs=[str(packet),str(source)],delta_review_projection=dict(packet=str(packet),snapshot_sha256=signature))
        return task,row

    def test_independent_supported_delta_remains_unapplied_and_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);task,_=self.fixture(root)
            with patch.object(review,'attest_review_transport',return_value={'spawn_id':'author'}):
                result=delta_review.validate(root,task,{'spawn_id':'different-reviewer'})
            self.assertTrue(result['passed']);self.assertFalse(result['applied']);self.assertFalse(result['original_scope_complete'])

    def test_rejects_self_review_missing_items_lost_facts_and_invented_evidence(self):
        cases=('self','missing','lost','invented','packet-only','stale')
        for case in cases:
            with self.subTest(case=case),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);task,row=self.fixture(root)
                if case=='lost':row['preservation']='lost'
                if case=='invented':row['evidence'][0]['excerpt']='Uncaptured assertion'
                if case=='packet-only':row['evidence'][0].update(path=task['inputs'][0],excerpt='claim')
                write(task['output'],dict(snapshot_sha256=task['delta_review_projection']['snapshot_sha256'],reviews=[] if case=='missing' else [row]))
                if case=='stale':write(root/'graph/candidate.json',{'changed':True})
                with patch.object(review,'attest_review_transport',return_value={'spawn_id':'author'}):
                    with self.assertRaises(ValueError):delta_review.validate(root,task,{'spawn_id':'author' if case=='self' else 'reviewer'})

    def test_cannot_prepare_more_work_during_active_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(jobs,'job_root',return_value=(Path(tmp),{'status':'queued'})):
                with self.assertRaisesRegex(ValueError,'stopped'):delta_review.prepare(tmp,'job',[])

    def test_removed_text_packet_is_only_preservation_evidence_never_factual_support(self):
        from onboarding.common import read
        for case in ('unresolved','supported','packet-only','invented','not-removed'):
            with self.subTest(case=case),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);task,row=self.fixture(root)
                packet=Path(task['delta_review_projection']['packet']);value=read(packet)
                value['items'][0]['before']=dict(statement='Eligible input produces payload. Original qualified relationship.')
                write(packet,value)
                row.update(verdict='owned-unknown',preservation='unresolved')
                packet_evidence=dict(path=str(packet),locator='items[claim].before.statement; removed sentence',excerpt='Original qualified relationship.')
                row['evidence'].append(packet_evidence)
                if case=='supported':row.update(verdict='supported',preservation='preserved')
                if case=='packet-only':row['evidence']=[packet_evidence]
                if case=='invented':packet_evidence['excerpt']='Invented missing fact'
                if case=='not-removed':packet_evidence['excerpt']='Eligible input produces payload'
                write(task['output'],dict(snapshot_sha256=task['delta_review_projection']['snapshot_sha256'],reviews=[row]))
                with patch.object(review,'attest_review_transport',return_value={'spawn_id':'author'}):
                    if case=='unresolved':
                        result=delta_review.validate(root,task,{'spawn_id':'independent'})
                        self.assertFalse(result['passed'])
                        self.assertFalse(result['applied'])
                    else:
                        with self.assertRaises(ValueError):delta_review.validate(root,task,{'spawn_id':'independent'})

    def test_followup_binds_rejected_review_and_includes_omitted_captured_page(self):
        from onboarding import convergence
        from onboarding.common import read
        for case in ('rejected','supported','uncollected'):
            with self.subTest(case=case),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);task,row=self.fixture(root)
                packet=Path(task['delta_review_projection']['packet']);task['name']='review'
                original=root/'original-page.json';write(original,dict(body=dict(storage=dict(value='Original source'))))
                omitted=root/'omitted-page.json';write(omitted,dict(body=dict(storage=dict(value='Captured relationship evidence'))))
                citation=dict(source_id='source',uri='local-page',version='1')
                candidate=read(root/'graph/candidate.json');candidate['claims']['claim']['sources']=[citation];write(root/'graph/candidate.json',candidate)
                capture=dict(records=[dict(source_id='source',uri='local-page',version='1',local_path=str(original)),dict(source_id='source',uri='omitted-page',version='28',page_id='1526828672',local_path=str(omitted))])
                write(root/'evidence/capture.json',capture)
                write(root/'control/convergence-queue.json',dict(tasks=[task],collected=[] if case=='uncollected' else ['review']))
                finding=dict(key='claim:claim',kind='claim',id='claim',claim_dependencies=['claim'],original=dict(reason='Add source page 1526828672 v28 to preserve the relationship'))
                diagnosis=dict(findings=[finding],snapshot_sha256='snapshot',review_sha256='failed-review',analysis_contract=dict(claim_schema={}))
                checks=dict(reviews=[dict(id='claim',verdict='supported' if case=='supported' else 'owned-unknown',reason='Missing source page 1526828672',preservation='unresolved')])
                with patch.object(jobs,'job_root',return_value=(root,dict(status='blocked',boundary='Fixed source scope'))), patch.object(convergence,'diagnose',return_value=diagnosis), patch.object(review,'task_state',return_value=dict(completed=True)), patch.object(review,'attest_review_transport',return_value=dict(spawn_id='independent')), patch.object(delta_review,'validate',return_value=checks):
                    if case=='rejected':
                        new=delta_review.followup(root,'job','review',['claim'])
                        self.assertIn(str(omitted),new['inputs'])
                        self.assertIn(task['output'],new['inputs'])
                        prepared=read(new['inputs'][0])
                        self.assertEqual('review',prepared['review_feedback']['task'])
                        self.assertNotIn(task['output'],prepared['evidence_paths'])
                        self.assertIn(task['output'],prepared['review_context_paths'])
                        self.assertEqual(['claim:claim'],[f['key'] for f in prepared['findings']])
                        self.assertEqual(2,len(read(root/'control/convergence-queue.json')['tasks']))
                        self.assertEqual(new['name'],delta_review.followup(root,'job','review',['claim'])['name'])
                        self.assertEqual(2,len(read(root/'control/convergence-queue.json')['tasks']))
                    else:
                        with self.assertRaises(ValueError):delta_review.followup(root,'job','review',['claim'])

    def test_packet_structural_excerpt_requires_own_exact_recomputed_git_proof(self):
        from onboarding import evidence
        from onboarding.common import read
        for case in ('tree','inventory','forged','not-git','bad-pin'):
            with self.subTest(case=case),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);task,row=self.fixture(root)
                packet=Path(task['delta_review_projection']['packet']);value=read(packet)
                citation=dict(source_id='code',uri='https://example.test/repo/tree/'+'a'*40+'/config',version='a'*40,excerpt='160000 commit '+'b'*40+'\tconfig')
                value['items'][0]['after']['sources']=[citation];write(packet,value)
                write(root/'evidence/capture.json',dict(records=[],baselines={}))
                row['evidence']=[dict(path=str(packet),locator='AFTER sources; exact pinned git ls-tree row',excerpt='invented' if case=='forged' else citation['excerpt'])]
                write(task['output'],dict(snapshot_sha256=task['delta_review_projection']['snapshot_sha256'],reviews=[row]))
                result=dict(evidence_kind='document' if case=='not-git' else 'git-tree-inventory' if case=='inventory' else 'git-tree-entry',verified=True)
                with patch.object(review,'attest_review_transport',return_value={'spawn_id':'author'}),patch.object(evidence,'verify_source',side_effect=ValueError('bad pinned tree') if case=='bad-pin' else None,return_value=result) as verify:
                    if case in ('tree','inventory'):
                        self.assertTrue(delta_review.validate(root,task,{'spawn_id':'independent'})['passed'])
                        verify.assert_called_once_with(citation,root,[],{})
                    else:
                        with self.assertRaises(ValueError):delta_review.validate(root,task,{'spawn_id':'independent'})

    def test_repository_directory_inventory_is_recomputed_and_bound_to_same_baseline(self):
        from onboarding import evidence
        from onboarding.common import read
        for case in ('pinned-root','other-root','wrong-source','wrong-commit'):
            with self.subTest(case=case),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);task,row=self.fixture(root);repo=root/'repos/code';repo.mkdir(parents=True)
                packet=Path(task['delta_review_projection']['packet']);value=read(packet)
                citation=dict(source_id='code',uri='https://example.test/repo/tree/'+'a'*40,version='a'*40,excerpt='complete ordered pinned tree rows')
                value['items'][0]['after']['sources']=[citation];write(packet,value)
                write(root/'evidence/capture.json',dict(records=[],baselines={'repo':dict(local_path='repos/code',source_id='code',commit='a'*40)}))
                row['evidence']=[dict(path=str(root/'repos/other') if case=='other-root' else str(repo),locator='complete pinned git ls-tree -r',excerpt=citation['excerpt'])]
                write(task['output'],dict(snapshot_sha256=task['delta_review_projection']['snapshot_sha256'],reviews=[row]))
                proof=dict(evidence_kind='git-tree-inventory',source_id='other' if case=='wrong-source' else 'code',commit='b'*40 if case=='wrong-commit' else 'a'*40,verified=True)
                with patch.object(review,'attest_review_transport',return_value={'spawn_id':'author'}),patch.object(evidence,'verify_source',return_value=proof):
                    if case=='pinned-root':self.assertTrue(delta_review.validate(root,task,{'spawn_id':'independent'})['passed'])
                    else:
                        with self.assertRaises(ValueError):delta_review.validate(root,task,{'spawn_id':'independent'})

    def test_prepare_reuses_exact_structural_proof_not_arbitrary_extra_input(self):
        from onboarding import convergence
        for pinned in (True,False):
            with self.subTest(pinned=pinned),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);_,_=self.fixture(root)
                raw=root/'source.txt';after=dict(id='claim',statement='Qualified runtime unknown',status='unknown',owner='owner',sources=[])
                packet=root/'author-packet.json';write(packet,dict(findings=[],evidence_paths=[str(raw)]))
                author=dict(name='author',inputs=[str(packet),str(raw)],output=str(root/'author.json'))
                evidence=dict(path=str(root/'repos/pinned'),locator='Complete pinned tree',excerpt='exact tree rows')
                write(author['output'],dict(adjudications=[dict(key='claim:claim',proposed_claim_update=after,obligations=[dict(evidence=[evidence])])]))
                write(root/'outputs/convergence-adjudications.json',dict(proposed_claim_updates=[dict(task='author',claim=after)]))
                write(root/'control/convergence-queue.json',dict(tasks=[author],collected=['author']))
                write(root/'evidence/capture.json',dict(records=[],baselines={}))
                with patch.object(jobs,'job_root',return_value=(root,dict(status='blocked'))),patch.object(review,'task_state',return_value=dict(completed=True)),patch.object(review,'attest_review_transport',return_value=dict(spawn_id='author')),patch.object(delta_review,'structural_evidence',return_value=pinned) as structural,patch.object(convergence,'verify_supplement',side_effect=ValueError('Unverified extra input')) as supplement:
                    if pinned:
                        task=delta_review.prepare(root,'job',[dict(task='author',claim_id='claim')])
                        self.assertIn('delta_review_projection',task)
                        supplement.assert_not_called()
                        structural.assert_called_once()
                    else:
                        with self.assertRaisesRegex(ValueError,'Unverified extra input'):delta_review.prepare(root,'job',[dict(task='author',claim_id='claim')])
