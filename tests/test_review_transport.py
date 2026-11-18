import json
import tempfile
import unittest
from pathlib import Path
from onboarding import jobs,review
from onboarding.proposals import collect
from onboarding.common import write,digest,read

class ReviewTransportTests(unittest.TestCase):
    def test_model_hash_typo_cannot_replace_transport_bound_input_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'job';packet=root/'packet.json';write(packet,{'items':['fixture']})
            task=jobs.task(root,'review_fixture','Review',[str(packet)],'review_fixture.json',{'packet_sha256':'expected','reviews':[]})
            home=Path(tmp)/'subagents';sid='a'*16;run=home/sid
            write(run/'state.json',{'result_complete':True,'app':'onboarding','agent':'onboarding-analyst','task':json.dumps(task)})
            (run/'result.txt').write_text('<onboarding-proposal>'+json.dumps({'task_name':task['name'],'proposal':{'packet_sha256':'model-copy-typo','reviews':[]}})+'</onboarding-proposal>')
            collect(root,task,sid,home);write(root/'control/agent-runs/review_fixture.json',{'spawn_id':sid})
            attested=review.attest_review_transport(root,task,home)
            self.assertEqual(digest(packet.read_bytes()),attested['packet_sha256'])
            self.assertEqual('model-copy-typo',read(task['output'])['packet_sha256'])
            archive=root/'control/input-history'/digest(packet.read_bytes())
            archive.parent.mkdir(parents=True,exist_ok=True);archive.write_bytes(packet.read_bytes())
            packet.write_text('changed bytes')
            with self.assertRaisesRegex(ValueError,'input changed'):review.attest_review_transport(root,task,home)
            self.assertEqual(attested,review.attest_review_transport(root,task,home,allow_archived_inputs=True))
            archive.write_text('tampered archive')
            with self.assertRaisesRegex(ValueError,'input changed'):review.attest_review_transport(root,task,home,allow_archived_inputs=True)
    def test_tampered_result_bytes_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'job';packet=root/'packet.json';write(packet,{})
            task=jobs.task(root,'review_fixture','Review',[str(packet)],'review_fixture.json',{'reviews':[]})
            home=Path(tmp)/'subagents';sid='a'*16;run=home/sid
            write(run/'state.json',{'result_complete':True,'app':'onboarding','agent':'onboarding-analyst','task':json.dumps(task)})
            (run/'result.txt').write_text('<onboarding-proposal>'+json.dumps({'task_name':task['name'],'proposal':{'reviews':[]}})+'</onboarding-proposal>')
            collect(root,task,sid,home);write(root/'control/agent-runs/review_fixture.json',{'spawn_id':sid})
            (run/'result.txt').write_text('changed result')
            with self.assertRaisesRegex(ValueError,'bytes changed'):review.attest_review_transport(root,task,home)
