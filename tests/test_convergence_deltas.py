import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding import convergence,jobs,review
from onboarding.common import write,read,digest


class VerifiedDeltaProposalTests(unittest.TestCase):
    def fixture(self,root):
        raw=root/'evidence/raw/doc';raw.parent.mkdir(parents=True);raw.write_text('Qualified behavior. Authority pending.')
        source=dict(source_id='source',uri='local:doc',version='1',locator='body',retrieved_at='2026-10-16T09:00:00Z',excerpt='Qualified behavior.')
        claim=dict(id='claim',statement='Behavior',status='supported',owner='solution-owner',sources=[source])
        write(root/'graph/candidate.json',dict(claims={'claim':claim},traceability_graphs={}))
        defect=dict(kind='claim',id='claim',verdict='defect',reason='Missing authority qualification')
        write(root/'outputs/semantic-review.json',dict(snapshot_sha256=digest((root/'graph/candidate.json').read_bytes()),reviews=[defect],defects=[defect]))
        write(root/'control/extraction-tasks.json',[])
        write(root/'evidence/capture.json',dict(records=[dict(source_id='source',uri='local:doc',version='1',local_path='evidence/raw/doc',sha256=digest(raw.read_bytes()),ancestors=[])],baselines={}))
        return raw,claim

    def run_case(self,root,bad_citation=False):
        raw,claim=self.fixture(root);job=dict(status='blocked',boundary='Configured application')
        with patch.object(jobs,'job_root',return_value=(root,job)):
            task=convergence.prepare(root,'fixture',['claim:claim'],propose_claim_updates=True)
            claim['statement']='Qualified behavior; authority pending.'
            if bad_citation:claim['sources'][0]['excerpt']='Invented passage'
            write(task['output'],dict(snapshot_sha256=read(root/'graph/candidate.json') and digest((root/'graph/candidate.json').read_bytes()),adjudications=[dict(key='claim:claim',decision='substantive',reason='Preserve authority',obligations=[dict(category='lost-condition-or-authority',reason='The pending qualifier applies',evidence=[dict(path=str(raw),locator='body',excerpt='Authority pending.')])],proposed_claim_update=claim)]))
            before=(root/'graph/candidate.json').read_bytes();report=(root/'outputs/semantic-review.json').read_bytes()
            with patch.object(review,'task_state',return_value={'completed':True}),patch.object(review,'attest_review_transport',return_value={}):
                if bad_citation:
                    with self.assertRaisesRegex(ValueError,'citation verification'):convergence.collect(root,'fixture')
                else:
                    result=convergence.collect(root,'fixture')
                    self.assertEqual(1,len(result['proposed_claim_updates']))
                    self.assertFalse(result['proposed_claim_updates'][0]['applied'])
                    self.assertFalse(result['accepted'])
            self.assertEqual(before,(root/'graph/candidate.json').read_bytes());self.assertEqual(report,(root/'outputs/semantic-review.json').read_bytes())

    def test_verified_delta_remains_unapplied_and_does_not_replace_failed_review(self):
        with tempfile.TemporaryDirectory() as tmp:self.run_case(Path(tmp))

    def test_invented_correction_citation_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:self.run_case(Path(tmp),bad_citation=True)

    def test_pending_is_capped_and_partial_collection_keeps_unfinished_tasks_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);tasks=[dict(name='task_'+str(i),output=str(root/('proposal_'+str(i)+'.json'))) for i in range(7)]
            write(root/'control/convergence-queue.json',dict(tasks=tasks,collected=[]))
            with patch.object(jobs,'job_root',return_value=(root,{})),patch.object(review,'task_state',return_value={'completed':False}):
                self.assertEqual(4,len(convergence.pending(root,'fixture')))
                result=convergence.collect(root,'fixture',partial=True)
                self.assertFalse(result['accepted'])
                self.assertEqual([],read(root/'control/convergence-queue.json')['collected'])
                with self.assertRaisesRegex(ValueError,'completed native analyst'):convergence.collect(root,'fixture')

    def test_structural_obligation_uses_exact_recomputed_proof_without_reading_directory(self):
        from onboarding import delta_review
        for pinned in (True,False):
            with self.subTest(pinned=pinned),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);raw,claim=self.fixture(root);job=dict(status='blocked',boundary='Configured application')
                with patch.object(jobs,'job_root',return_value=(root,job)):
                    task=convergence.prepare(root,'fixture',['claim:claim'],propose_claim_updates=True)
                    directory=root/'repos/pinned';directory.mkdir(parents=True)
                    evidence=dict(path=str(directory),locator='Complete pinned git ls-tree -r',excerpt='exact pinned tree rows')
                    write(task['output'],dict(snapshot_sha256=digest((root/'graph/candidate.json').read_bytes()),adjudications=[dict(key='claim:claim',decision='substantive',reason='Bind structural provenance',obligations=[dict(category='missing-local-citation',reason='Pinned inventory proof',evidence=[evidence])],proposed_claim_update=claim)]))
                    with patch.object(review,'task_state',return_value=dict(completed=True)),patch.object(review,'attest_review_transport',return_value={}),patch.object(delta_review,'structural_evidence',return_value=pinned) as verify:
                        if pinned:
                            result=convergence.collect(root,'fixture')
                            self.assertFalse(result['accepted'])
                            self.assertEqual('same-baseline-structural-evidence-v1',result['supplemental_pinned_evidence'][0]['contract'])
                            verify.assert_called_once_with(root,dict(after=claim),directory,evidence['excerpt'],task['inputs'][0],task['inputs'])
                        else:
                            with self.assertRaises(ValueError):convergence.collect(root,'fixture')

    def test_comparison_finding_can_correct_only_its_actual_named_primary_dependency(self):
        from onboarding import delta_review
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);raw,claim=self.fixture(root);graph=read(root/'graph/candidate.json')
            graph['traceability_graphs']={'traceability':{'graph':{'links':{'cmp':dict(id='traceability:cmp',claim_ids=['claim'])}}}};write(root/'graph/candidate.json',graph)
            finding=dict(kind='comparison',id='traceability:cmp',verdict='defect',reason='The relied-upon primary claim omits its own authority qualifier')
            write(root/'outputs/semantic-review.json',dict(snapshot_sha256=digest((root/'graph/candidate.json').read_bytes()),reviews=[finding],defects=[finding]))
            with patch.object(jobs,'job_root',return_value=(root,dict(status='blocked',boundary='Fixed scope'))):
                with self.assertRaisesRegex(ValueError,'actual dependent'):convergence.prepare(root,'fixture',['comparison:traceability:cmp'],propose_claim_updates=True,target_claim_ids=['invented'])
                task=convergence.prepare(root,'fixture',['comparison:traceability:cmp'],propose_claim_updates=True,target_claim_ids=['claim'])
                after=__import__('copy').deepcopy(claim);after['statement']='Qualified behavior; authority pending.';after['sources'][0]['excerpt']='Qualified behavior. Authority pending.'
                row=dict(key='comparison:traceability:cmp',decision='substantive',reason='Own source supports the missing authority',obligations=[dict(category='lost-condition-or-authority',reason='Carry the pending qualifier',evidence=[dict(path=str(raw),locator='body',excerpt='Authority pending.')])],proposed_claim_updates=[after])
                write(task['output'],dict(snapshot_sha256=digest((root/'graph/candidate.json').read_bytes()),adjudications=[row]))
                before=(root/'graph/candidate.json').read_bytes();failed=(root/'outputs/semantic-review.json').read_bytes()
                with patch.object(review,'task_state',return_value={'completed':True}),patch.object(review,'attest_review_transport',return_value={}):
                    aggregate=convergence.collect(root,'fixture');self.assertEqual(after,aggregate['proposed_claim_updates'][0]['claim'])
                    reviewer=delta_review.prepare(root,'fixture',[dict(task=task['name'],claim_id='claim')])
                item=read(reviewer['delta_review_projection']['packet'])['items'][0]
                self.assertEqual(claim,item['before']);self.assertEqual(after,item['after']);self.assertEqual('comparison',item['findings'][0]['kind'])
                self.assertEqual(before,(root/'graph/candidate.json').read_bytes());self.assertEqual(failed,(root/'outputs/semantic-review.json').read_bytes())
