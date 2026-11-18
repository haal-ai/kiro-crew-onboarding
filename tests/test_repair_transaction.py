import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding import jobs,repair,review
from onboarding.common import read,write,digest


class RepairTransactionTests(unittest.TestCase):
    def fixture(self,root,name):
        path=root/'proposals'/(name+'.json')
        original={'claims':[{'id':'flag','text':'before'},{'id':'other','text':'stable'}],'document':{'nodes':[],'metadata':{'authority':'original'}},'triage_updates':['original']}
        write(path,original)
        replacement=copy.deepcopy(original);replacement['claims'][0]['text']='corrected'
        replacement['triage_updates']=['unassigned'];replacement['document']['metadata']={'authority':'unassigned'}
        task=jobs.task(root,'repair_2_'+name,'bounded',[str(path)],'repair_2_'+name+'.json',{})
        write(task['output'],{'replacement':replacement})
        review.record_run(root,'fixture',task['name'],'spawn-'+name,'completed')
        write(root/'control/tasks'/(name+'.json'),{'output':str(path)})
        return {'repair':task,'original':{'name':name,'output':str(path)},'before_sha256':digest(path.read_bytes()),'flags':[{'kind':'claim','id':'flag'}]}

    def test_metadata_preserved_and_receipts_survive_later_rejection(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(jobs,'job_root') as job_root:
            root=Path(tmp);job_root.return_value=(root,{})
            first=self.fixture(root,'first');second=self.fixture(root,'second')
            raw=read(second['repair']['output']);raw['replacement']['claims'][1]['text']='outside scope';write(second['repair']['output'],raw)
            review.record_run(root,'fixture',second['repair']['name'],'spawn-second','completed')
            write(root/'control/repair-targets.json',[first,second])
            with self.assertRaisesRegex(ValueError,'unflagged scope'): repair.apply(root,'fixture')
            receipts=read(root/'outputs/repair-receipts.json');self.assertEqual(1,len(receipts))
            self.assertEqual(['document.metadata','triage_updates'],receipts[0]['discarded_unflagged_metadata'])
            value=read(first['original']['output']);self.assertEqual(['original'],value['triage_updates'])
            self.assertEqual('corrected',value['claims'][0]['text'])
            with self.assertRaisesRegex(ValueError,'unflagged scope'): repair.apply(root,'fixture')
            self.assertEqual(receipts,read(root/'outputs/repair-receipts.json'))

    def test_prewrite_recovery_requires_exact_preimage_and_applied_output(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(jobs,'job_root') as job_root:
            root=Path(tmp);job_root.return_value=(root,{})
            target=self.fixture(root,'first');path=Path(target['original']['output']);original=read(path)
            write(root/'control/repair-targets.json',[target])
            write(root/'control/superseded-proposals'/('first-'+target['before_sha256']+'.json'),original)
            replacement,_=repair.bounded_metadata(original,read(target['repair']['output'])['replacement'],target['flags']);write(path,replacement)
            self.assertTrue(repair.apply(root,'fixture')[0]['recovered_prewrite'])
            self.assertEqual([],repair.apply(root,'fixture'))

    def test_prewrite_recovery_rejects_changed_current_proposal(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(jobs,'job_root') as job_root:
            root=Path(tmp);job_root.return_value=(root,{})
            target=self.fixture(root,'first');path=Path(target['original']['output']);original=read(path)
            write(root/'control/repair-targets.json',[target])
            write(root/'control/superseded-proposals'/('first-'+target['before_sha256']+'.json'),original)
            original['claims'][0]['text']='unexpected';write(path,original)
            with self.assertRaisesRegex(ValueError,'Proposal changed'): repair.apply(root,'fixture')
