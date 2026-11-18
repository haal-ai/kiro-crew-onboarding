import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import networkx as nx
from onboarding import jobs,repair
from onboarding.common import write,read
from onboarding.repair import unchanged_scope

class RepairEvidenceScopeTests(unittest.TestCase):
    def test_optional_evidence_changes_only_the_flagged_object_and_claim(self):
        original={'claims':[{'id':'old'}],'document':{'nodes':[{'id':'target','claim_ids':['old']},{'id':'other','claim_ids':['old']}]}}
        replacement={'claims':[{'id':'old'},{'id':'new','sources':[{'repository':'pin'}]}],'document':{'nodes':[{'id':'target','claim_ids':['old','new']},{'id':'other','claim_ids':['old']}]}}
        flags=[{'kind':'claim','id':'new','new_evidence':True},{'kind':'object','id':'target'}]
        self.assertEqual(unchanged_scope(original,flags),unchanged_scope(replacement,flags))
        replacement['document']['nodes'][1]['label']='Unauthorized unrelated change'
        self.assertNotEqual(unchanged_scope(original,flags),unchanged_scope(replacement,flags))

    def test_one_sided_gap_targets_existing_claim_owner_without_adding_counterpart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pin=root/'repo';pin.mkdir()
            task={'name':'repo_1','output':str(root/'proposals/repo_1.json'),'inputs':[str(pin)],'schema':{'claims':[],'document':{}}}
            write(task['output'],{'claims':[{'id':'old'}],'document':{'nodes':[{'id':'node','claim_ids':['old']}],'edges':[]}})
            write(root/'control/extraction-tasks.json',[task]);write(root/'control/tasks/repair_1_fixture.json',{})
            write(root/'evidence/capture.json',{'records':[],'baselines':{'https://example.test/repo':{'local_path':'repo'}}})
            write(root/'graph/candidate.json',{})
            issue={'kind':'comparison','id':'trace:gap','reason':'Positive local evidence was overlooked'}
            write(root/'outputs/semantic-review.json',{'defects':[issue]})
            g=nx.MultiDiGraph();g.add_node('implemented:repo_1::node',origin_graph='repo_1',claim_ids=['old'])
            link={'target_refs':[],'claim_ids':['old']}
            store=SimpleNamespace(names=lambda kind:['trace'],graphs={'trace':SimpleNamespace(graph={'links':{'trace:gap':link}}),'implemented':g},descriptor=lambda graph:{'target_graph':'implemented'},resolve=lambda graph,ref:g.nodes[ref])
            with patch.object(jobs,'job_root',return_value=(root,{})),patch('onboarding.graphlib.store.GraphStore',return_value=store):
                repair.tasks(root,'fixture','review','semantic defect',1)
            flags=read(root/'control/repair-targets.json')[0]['flags']
            self.assertTrue(any(f.get('new_evidence') and f['repository']=='https://example.test/repo' for f in flags))
            self.assertEqual([],link['target_refs'])
