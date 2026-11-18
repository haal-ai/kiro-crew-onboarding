import tempfile
import unittest
from pathlib import Path
from onboarding.common import write,capture
from onboarding.published import artifact_path, present

class PublishedTests(unittest.TestCase):
    def test_history_indexed_raw_evidence_is_published_and_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);ref=capture(root,'{"actual":"response"}',{'source_type':'github-history'})
            write(root/'history/api-index.json',{'endpoint-hash':ref})
            paths={a['path'] for a in present({'workspace':str(root),'status':'draft'})['artifacts']}
            self.assertIn(ref['local_path'],paths);self.assertIn('history/api-index.json',paths)
            self.assertEqual(artifact_path(root,ref['local_path']),root/ref['local_path'])
            path=root/ref['local_path'];path.chmod(0o644);path.write_text('changed')
            with self.assertRaisesRegex(ValueError,'evidence bytes changed'):artifact_path(root,ref['local_path'])

    def test_capture_is_available_before_graph_and_raw_is_registered_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            write(root/'evidence/capture.json', {'records':[{'local_path':'evidence/raw/aa/registered'}]})
            for value in ('evidence/raw/aa/registered','evidence/raw/aa/unregistered','control/private.json','graph/candidate.json','graph/graph.json'):
                path=root/value;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('{}')
            job=present({'workspace':str(root),'status':'blocked','events':[{'message':'Proposal missing'}]})
            self.assertEqual('Proposal missing',job['error'])
            paths={a['path'] for a in job['artifacts']}
            self.assertIn('evidence/capture.json',paths)
            self.assertIn('evidence/raw/aa/registered',paths)
            self.assertIn('graph/graph.json',paths)
            self.assertTrue(job['graph_ready'])
            for value in ('../escape','control/private.json','graph/candidate.json','evidence/raw/aa/unregistered'):
                with self.assertRaises(ValueError): artifact_path(root,value)
            for a in job['artifacts']: self.assertTrue(artifact_path(root,a['path']).is_file())
    def test_symlink_escape_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'job';root.mkdir();outside=Path(tmp)/'private';outside.write_text('private')
            (root/'outputs').mkdir();(root/'outputs/link').symlink_to(outside)
            with self.assertRaises(ValueError): artifact_path(root,'outputs/link')

    def test_blocked_event_retains_actual_progress(self):
        from onboarding import jobs
        from onboarding.cli import dispatch
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp)/'data';source=Path(tmp)/'fixture.txt';source.write_text('Synthetic')
            job=jobs.create(data,{'name':'Fixture','boundary':'Synthetic test only','sources':[{'type':'local','location':str(source)}]})
            jobs.event(data,job,'analysis','Started',40)
            value=dispatch('event',{'data_dir':str(data),'job_id':job['id'],'phase':'blocked','message':'Missing proposal','progress':0,'status':'blocked'})
            self.assertEqual(40,value['progress'])
            self.assertEqual(2,len(value['events']))

    def test_bounded_queue_progress_is_visible_without_accepting_proposals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            write(root/'control/convergence-queue.json',dict(tasks=[dict(name='first'),dict(name='second')],collected=['first']))
            write(root/'outputs/convergence-adjudications.json',dict(proposed_claim_updates=[dict(claim={'id':'candidate'})]))
            job=present({'workspace':str(root),'status':'queued'})
            self.assertEqual(dict(total_tasks=2,collected_tasks=1,pending_tasks=1,proposed_claim_updates=1,diagnosis_is_acceptance=False),job['convergence'])
            self.assertFalse(job['graph_ready'])
