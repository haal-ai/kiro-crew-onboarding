import copy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from onboarding import review_reuse as reuse
from onboarding.common import read,write,digest
from onboarding.analysis_contract import contract


class ReviewReuseTests(unittest.TestCase):
    def fixture(self,root):
        write(root/'evidence/capture.json',{'fixed':'evidence'})
        write(root/'outputs/practices.json',{'established':[]})
        store=SimpleNamespace(meta={'claims':{'a':{'statement':'original'},'b':{'statement':'failed'}}})
        items=[{'kind':'claim','id':k,'claim_ids':[k]} for k in ('a','b')]
        result=[dict(kind='claim',id=k,verdict='supported' if k=='a' else 'defect',reason='Exact original reasoning') for k in ('a','b')]
        output=root/'review.json';write(output,{'reviews':result})
        snapshot=root/'snapshot.json';write(snapshot,{})
        packet=root/'packet.json';write(packet,dict(items=items,snapshot_sha256=digest(snapshot.read_bytes()),capture_sha256=digest((root/'evidence/capture.json').read_bytes()),practices_sha256=digest((root/'outputs/practices.json').read_bytes())))
        task={'name':'original','output':str(output),'inputs':[str(packet),str(snapshot)],'instructions':'legacy instructions','analysis_contract':contract()};proof={'spawn_id':'native'}
        self.enterContext(patch('onboarding.graphlib.store.GraphStore',return_value=copy.deepcopy(store)))
        rows=[dict(item=i,fingerprint=reuse.fingerprint(i,store),review=r,task=task,transport=proof,
                   original_contract=contract(),legacy_instructions_sha256=digest(task['instructions'].encode()),capture_sha256=digest((root/'evidence/capture.json').read_bytes()),practices_sha256=digest((root/'outputs/practices.json').read_bytes())) for i,r in zip(items,result)]
        write(root/'control/semantic-review-reuse.json',{'rows':rows})
        return store,items,rows,proof

    def test_only_unchanged_supported_items_reuse_and_failure_remains_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);store,items,rows,proof=self.fixture(root)
            with patch('onboarding.review.attest_review_transport',return_value=proof):
                retained,pending=reuse.select(root,store,items)
                self.assertEqual([rows[0]],retained);self.assertEqual([items[1]],pending)
                store.meta['claims']['a']['statement']='changed'
                self.assertEqual(([],items),reuse.select(root,store,items))

    def test_changed_capture_contract_or_verdict_cannot_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);store,items,rows,proof=self.fixture(root)
            with patch('onboarding.review.attest_review_transport',return_value=proof):
                write(root/'evidence/capture.json',{'fixed':'changed'})
                self.assertEqual(([],items),reuse.select(root,store,items))
            store,items,rows,proof=self.fixture(root)
            rows[0]['original_contract']=None;write(root/'control/semantic-review-reuse.json',{'rows':rows})
            self.assertEqual(([],items),reuse.select(root,store,items))
            store,items,rows,proof=self.fixture(root)
            write(Path(rows[0]['task']['output']),{'reviews':[]})
            with patch('onboarding.review.attest_review_transport',return_value=proof):
                with self.assertRaisesRegex(ValueError,'verdict changed'):reuse.select(root,store,items)

    def test_transport_identity_is_rechecked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);store,items,rows,proof=self.fixture(root)
            with patch('onboarding.review.attest_review_transport',return_value={'spawn_id':'another'}):
                with self.assertRaisesRegex(ValueError,'transport changed'):reuse.select(root,store,items)

    def test_content_subset_rejects_structural_and_uncited_assertions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'evidence/capture.json',{'records':[{'uri':'captured-page'}]})
            item={'kind':'claim','id':'a'};claim={'statement':'The caller supplies a context','sources':[{'uri':'captured-page'}]}
            store=SimpleNamespace(meta={'claims':{'a':claim}})
            self.assertTrue(reuse.content_claim(root,store,item))
            claim['statement']='All tracked inventory entries are covered'
            self.assertFalse(reuse.content_claim(root,store,item))
            claim['statement']='The caller supplies a context';claim['sources']=[]
            self.assertFalse(reuse.content_claim(root,store,item))

    def test_newer_failure_never_falls_back_to_older_support(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);store,items,rows,proof=self.fixture(root)
            newer=copy.deepcopy(rows[0]);newer['review']=dict(newer['review'],verdict='defect',reason='Concrete newer obligation')
            path=root/'control/semantic-review-history/newer.json';write(path,{'snapshot_sha256':'newer','rows':[newer]})
            write(root/'control/semantic-review-history.json',[{'path':str(path),'sha256':digest(path.read_bytes()),'snapshot_sha256':'newer'}])
            self.assertEqual(([],items),reuse.select(root,store,items))

    def test_unchanged_failure_cannot_become_pass_by_judge_oscillation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);store,items,rows,proof=self.fixture(root)
            newer=copy.deepcopy(rows[1]);newer['review']=dict(newer['review'],verdict='supported')
            path=root/'control/semantic-review-history/newer.json';write(path,{'snapshot_sha256':'newer','rows':[newer]})
            write(root/'control/semantic-review-history.json',[{'path':str(path),'sha256':digest(path.read_bytes()),'snapshot_sha256':'newer'}])
            with patch('onboarding.review.attest_review_transport',return_value=proof):
                with self.assertRaisesRegex(ValueError,'explicit adjudication'):reuse.select(root,store,items)

    def test_unchanged_valid_owned_unknown_keeps_its_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);store,items,rows,proof=self.fixture(root)
            store.meta['claims']['a']['status']='unknown';rows[0]['fingerprint']=reuse.fingerprint(items[0],store)
            rows[0]['review'].update(verdict='owned-unknown',owner='accountable role',next_evidence='specific missing execution evidence')
            write(rows[0]['task']['output'],{'reviews':[r['review'] for r in rows]});write(root/'control/semantic-review-reuse.json',{'rows':rows})
            with patch('onboarding.review.attest_review_transport',return_value=proof),patch('onboarding.graphlib.store.GraphStore',return_value=copy.deepcopy(store)):
                retained,pending=reuse.select(root,store,items)
                self.assertEqual('owned-unknown',retained[0]['review']['verdict']);self.assertEqual([items[1]],pending)

    def test_extraction_relocation_is_not_content_change(self):
        before=dict(kind='extraction',id='repo_1',proposal='/old/stage.json',proposal_sha256='same',assignment='fixed original scope')
        after=dict(before,proposal='/new/stage.json')
        self.assertEqual(reuse.fingerprint(before,None),reuse.fingerprint(after,None))
        self.assertNotEqual(reuse.fingerprint(before,None),reuse.fingerprint(dict(after,proposal_sha256='changed'),None))

    def test_same_items_ignores_order_but_rejects_value_changes_and_duplicates(self):
        rows=[dict(kind='claim',id='a',claim_ids=['a']),dict(kind='claim',id='b',claim_ids=['b'])]
        self.assertTrue(reuse.same_items(rows,list(reversed(rows))))
        self.assertFalse(reuse.same_items(rows,[rows[0],dict(rows[1],claim_ids=['changed'])]))
        self.assertFalse(reuse.same_items(rows,[rows[0],rows[0]]))
        retained=[{'review':dict(kind='claim',id='a',verdict='supported')},{'review':dict(kind='claim',id='b',verdict='defect')}]
        self.assertTrue(reuse.same_items(retained,list(reversed(retained)),True))
