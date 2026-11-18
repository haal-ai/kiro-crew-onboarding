import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding import jobs,resolution_reuse as reuse
from onboarding.common import read,write,digest


class ResolutionReuseTests(unittest.TestCase):
    def fixture(self,root):
        write(root/'graph/candidate.json',{});write(root/'evidence/capture.json',{})
        flags=[dict(id=key,classification='unknown',scope='exact '+key) for key in ('a','b')]
        packet=root/'packet.json';write(packet,flags)
        task=jobs.task(root,'resolutions_original','Resolve exact local facets',[str(packet),str(root/'graph/candidate.json'),str(root/'evidence/capture.json')],'resolutions_original.json',{'decisions':[]})
        decisions=[dict(id=key,disposition='explicit-unknown',reason='Pinned local scope stays unknown',claim_ids=['claim']) for key in ('a','b')]
        write(task['output'],{'decisions':decisions})
        write(root/'control/agent-runs/resolutions_original.json',dict(state='completed',task_sha256=digest((root/'control/tasks/resolutions_original.json').read_bytes()),output_sha256=digest(Path(task['output']).read_bytes())))
        write(root/'control/resolution-batches.json',[task]);return flags,task,decisions

    def test_new_or_changed_facets_are_fresh_unchanged_decisions_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);flags,task,decisions=self.fixture(root)
            changed=dict(flags[1],scope='new supporting facet');new=dict(id='c',classification='unknown')
            with patch('onboarding.review.attest_review_transport',return_value={'spawn_id':'authentic'}):
                self.assertEqual([changed,new],reuse.prepare(root,[flags[0],changed,new]))
                self.assertEqual([decisions[0]],reuse.decisions(root,{x['id']:x for x in [flags[0],changed,new]}))
                write(root/'control/resolution-batches.json',[])
                self.assertEqual([changed,new],reuse.prepare(root,[flags[0],changed,new]))

    def test_changed_primary_or_capture_rejects_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);flags,task,decisions=self.fixture(root)
            with patch('onboarding.review.attest_review_transport',return_value={'spawn_id':'authentic'}):
                reuse.prepare(root,flags);write(root/'graph/candidate.json',{'changed':True})
                with self.assertRaisesRegex(ValueError,'Stale'):reuse.decisions(root,{x['id']:x for x in flags})
                self.assertEqual(flags,reuse.prepare(root,flags))

    def test_changed_native_output_cannot_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);flags,task,decisions=self.fixture(root)
            write(task['output'],{'decisions':[]})
            with self.assertRaisesRegex(ValueError,'native receipt changed'):reuse.prepare(root,flags)

    def test_corrected_pairing_cannot_drop_an_external_role(self):
        before=[dict(source_refs=['service','external'],target_refs=[])]
        paired=dict(source_refs=['service'],target_refs=['implementation'])
        with self.assertRaisesRegex(ValueError,'external'):reuse.preserve_references(before,[paired])
        reuse.preserve_references(before,[paired,dict(source_refs=['external'],target_refs=[])])
