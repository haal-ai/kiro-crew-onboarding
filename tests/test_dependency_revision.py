import copy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import networkx as nx
from onboarding import dependency_revision as delta
from onboarding.common import read,write,digest


def store(claims):
    graph=nx.DiGraph()
    graph.add_node('intended:a',claim_ids=['a'])
    graph.add_node('intended:b',claim_ids=['b'])
    return SimpleNamespace(meta={'claims':claims},graphs={'intended':graph},names=lambda kind:['intended'])


class DependencyRevisionTests(unittest.TestCase):
    def test_only_changed_claim_users_and_flagged_comparisons_are_selected(self):
        old=store({'a':{'statement':'before'},'b':{'statement':'same'}})
        new=store({'a':{'statement':'corrected'},'b':{'statement':'same'}})
        links=[{'id':key,'claim_ids':[key],'source_refs':['intended:'+key],'target_refs':[]} for key in ('a','b')]
        selected,changed=delta.affected(old,new,links,[])
        self.assertEqual(['a'],selected);self.assertEqual(['a'],changed)
        self.assertEqual(['a','b'],delta.affected(old,new,links,['traceability:b'])[0])
        new.graphs['intended'].add_node('invented',claim_ids=[])
        with self.assertRaisesRegex(ValueError,'topology'):delta.affected(old,new,links,[])

    def test_only_exact_reviewed_additions_are_allowed_and_dependencies_selected(self):
        old=store({'a':{},'b':{}});new=store({'a':{},'b':{},'c':{}})
        new.graphs['intended'].add_node('intended:c',claim_ids=['c'])
        new.graphs['intended'].add_edge('intended:b','intended:c',id='flow',claim_ids=['c'])
        links=[{'id':'b','claim_ids':['b'],'source_refs':['intended:b'],'target_refs':[]}]
        allowed={'intended':{'nodes':{'intended:c'},'edges':{'flow'}}}
        self.assertEqual((['b'],['c']),delta.affected(old,new,links,[],allowed))
        new.graphs['intended'].remove_node('intended:a')
        with self.assertRaisesRegex(ValueError,'topology'):delta.affected(old,new,links,[],allowed)

    def test_existing_edge_identity_cannot_be_rewired(self):
        old=store({'a':{},'b':{}});new=store({'a':{},'b':{}})
        old.graphs['intended'].add_edge('intended:a','intended:b',id='flow')
        new.graphs['intended'].add_edge('intended:b','intended:a',id='flow')
        with self.assertRaisesRegex(ValueError,'rewired'):delta.affected(old,new,[],[])

    def test_added_comparisons_are_bounded_and_originals_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);old=[{'id':'a','source_refs':['intended:a'],'target_refs':[],'metadata':{'keep':True}}]
            checkpoint=root/'checkpoint.json';write(checkpoint,{'completed_dependencies':[],'reconciliation':{'document':{'links':old}}})
            packet=root/'packet.json';write(packet,{'assigned_refs':['implemented:new'],'side':'implemented'})
            output=root/'delta.json';fresh={'id':'added::new','source_refs':[],'target_refs':['implemented:new']};write(output,{'document':{'links':[fresh]}})
            state={'checkpoint':str(checkpoint),'tasks':[{'name':'added','inputs':[str(packet)],'output':str(output)}],'added_refs':{'implemented':['implemented:new']}}
            with patch.object(delta.jobs,'job_root',return_value=(root,{})),patch.object(delta.review,'task_state',return_value={'completed':True}):
                delta.assemble(root,'example',state)
                self.assertEqual([old[0],fresh],read(root/'proposals/reconciliation.json')['document']['links'])
                write(output,{'document':{'links':[dict(fresh,target_refs=['implemented:unassigned'])]}})
                with self.assertRaisesRegex(ValueError,'outside assigned'):delta.assemble(root,'example',state)

    def test_retained_evidence_hashes_are_checked_after_shared_inputs_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);proposal=root/'proposal';proposal.write_bytes(b'original proposal')
            evidence=root/'evidence';evidence.write_bytes(b'pinned input')
            path=root/'checkpoint.json'
            write(path,{'completed_dependencies':[{'proposal_archive':str(proposal),'run':{'output_sha256':digest(proposal.read_bytes())},'task':{'input_hashes':{'former-path':digest(evidence.read_bytes())}},'archived_inputs':{'former-path':str(evidence)}}]})
            delta.validate_checkpoint(path)
            evidence.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'evidence changed'):delta.validate_checkpoint(path)
            evidence.write_bytes(b'pinned input');proposal.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'proposal changed'):delta.validate_checkpoint(path)

    def test_merge_preserves_untouched_claims_and_rejects_identity_or_coverage_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);old=[{'id':'a','source_refs':['intended:a'],'target_refs':[],'reason':'old'}, {'id':'b','source_refs':['intended:b'],'target_refs':[],'metadata':{'keep':True}}]
            checkpoint=root/'checkpoint.json';write(checkpoint,{'completed_dependencies':[],'reconciliation':{'document':{'links':old}}})
            packet=root/'packet.json';write(packet,{'assigned_ids':['a']})
            output=root/'delta.json';replacement=dict(old[0],reason='corrected');write(output,{'document':{'links':[replacement]}})
            state={'checkpoint':str(checkpoint),'tasks':[{'name':'delta','inputs':[str(packet)],'output':str(output)}]}
            with patch.object(delta.jobs,'job_root',return_value=(root,{})),patch.object(delta.review,'task_state',return_value={'completed':True}):
                result=delta.assemble(root,'example',state)
                self.assertEqual(1,result['recomputed'])
                self.assertEqual(old[1],read(root/'proposals/reconciliation.json')['document']['links'][1])
                write(output,{'document':{'links':[dict(replacement,id='new')]}})
                with self.assertRaisesRegex(ValueError,'identities'):delta.assemble(root,'example',state)
                write(output,{'document':{'links':[dict(replacement,source_refs=[])]}})
                with self.assertRaisesRegex(ValueError,'reference coverage'):delta.assemble(root,'example',state)

    def test_scope_revision_retains_original_review_flags_without_changed_claims(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);graph=store({'a':{},'b':{}})
            links=[{'id':key,'claim_ids':[key],'source_refs':['intended:'+key],'target_refs':[]} for key in ('a','b')]
            checkpoint=root/'checkpoint.json';write(checkpoint,{})
            prior={'candidate':{},'revision':{'reason':'Recorded available-source scope gaps were examined'},'reconciliation':{'document':{'links':links}},'semantic_review':{'defects':[{'kind':'comparison','id':'traceability:b'}]}}
            write(root/'graph/candidate.json',{});write(root/'evidence/claims.json',{'claims':[]});write(root/'evidence/capture.json',{});write(root/'outputs/semantic-review.json',prior['semantic_review']);write(root/'control/reconciliation-batches.json',{'tasks':[]})
            with patch.object(delta,'validate_checkpoint',return_value=prior),patch.object(delta,'GraphStore',return_value=graph):
                tasks=delta.tasks(root,{'instructions':'Compare exact local facets','schema':{'document':{'links':[]}}},checkpoint)
            self.assertEqual(1,len(tasks));self.assertEqual(['b'],read(tasks[0]['inputs'][0])['assigned_ids'])
            self.assertEqual(1,read(root/'control/reconciliation-batches.json')['retained_comparisons'])

    def test_later_failed_flags_append_without_rewriting_existing_live_assignments(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'graph/candidate.json',{});signature=digest((root/'graph/candidate.json').read_bytes())
            checkpoint=root/'checkpoint.json';write(checkpoint,{})
            links=[{'id':x,'claim_ids':[x],'source_refs':['intended:'+x],'target_refs':[]} for x in ('a','b')]
            original_task={'name':'already_running','packet':'must stay exact'}
            state=dict(mode='dependency-delta-v1',primary_sha256=signature,tasks=[original_task],affected_ids=['a'],changed_claim_ids=[],retained_comparisons=1)
            write(root/'control/reconciliation-batches.json',state)
            write(root/'outputs/semantic-review.json',{'defects':[]})
            write(root/'control/semantic-review-reuse.json',{'rows':[{'review':{'kind':'comparison','id':'traceability:b','verdict':'defect','reason':'Original retained finding'}}]})
            write(root/'evidence/capture.json',{});write(root/'control/dependency-revisions'/(signature+'-primary.json'),{});write(root/'control/dependency-revisions'/(signature+'-claims.json'),{})
            prior=dict(reconciliation={'document':{'links':links}},revision={'reason':'Original fixed-scope review retained'},semantic_review={'defects':[]})
            with patch.object(delta,'validate_checkpoint',return_value=prior):
                tasks=delta.tasks(root,{'instructions':'Exact evidence','schema':{}},checkpoint)
                self.assertEqual(original_task,tasks[0]);self.assertEqual(2,len(tasks))
                self.assertEqual(['b'],read(tasks[1]['inputs'][0])['assigned_ids'])
                self.assertEqual(tasks,delta.tasks(root,{'instructions':'Exact evidence','schema':{}},checkpoint))
            self.assertEqual(['a','b'],read(root/'control/reconciliation-batches.json')['affected_ids'])

    def test_displaced_external_role_gets_fresh_one_sided_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);original={'id':'a','source_refs':['intended:service','intended:external'],'target_refs':[]}
            checkpoint=root/'checkpoint.json';write(checkpoint,{'completed_dependencies':[],'reconciliation':{'document':{'links':[original]}}})
            packet=root/'packet.json';write(packet,{'assigned_ids':['a']});signature='a'*64
            output=root/'delta.json';write(output,{'document':{'links':[dict(original,source_refs=['intended:service'])]}})
            task={'name':'delta','inputs':[str(packet)],'output':str(output),'schema':{'document':{'links':[]}}}
            state={'checkpoint':str(checkpoint),'tasks':[task],'primary_sha256':signature,'residual_tasks':[],'added_refs':{}}
            write(root/'control/reconciliation-batches.json',state);write(root/'evidence/capture.json',{})
            for suffix in ('primary','claims'):write(root/'control/dependency-revisions'/(signature+'-'+suffix+'.json'),{})
            with patch.object(delta.jobs,'job_root',return_value=(root,{})),patch.object(delta.review,'task_state',return_value={'completed':True}):
                residual=delta.residual_tasks(root,'fixture')
                self.assertEqual(['intended:external'],read(residual[0]['inputs'][0])['assigned_refs'])
                self.assertEqual({'assigned_ids':['a']},read(packet))
                fresh={'id':residual[0]['name']+'::external','source_refs':['intended:external'],'target_refs':[],'correspondences':[]}
                write(residual[0]['output'],{'document':{'links':[fresh]}})
                delta.assemble(root,'fixture',read(root/'control/reconciliation-batches.json'))
                final=read(root/'proposals/reconciliation.json')['document']['links']
                self.assertEqual({'intended:service','intended:external'},{r for x in final for r in x['source_refs']})
                write(residual[0]['output'],{'document':{'links':[dict(fresh,target_refs=['implemented:invented'])]}})
                with self.assertRaisesRegex(ValueError,'cannot invent a counterpart'):delta.assemble(root,'fixture',read(root/'control/reconciliation-batches.json'))

    def test_cached_checkpoint_survives_scaffold_invalidation_of_current_reconciliation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'control/reassessments.json',[{'analysis_fingerprint':'cached'}])
            checkpoint=root/'control/dependency-revisions/cached.json';write(checkpoint,{'originals':'preserved'})
            self.assertFalse((root/'proposals/reconciliation.json').exists())
            self.assertEqual(checkpoint,delta.checkpoint(root))

    def test_later_activation_checkpoints_actual_reviewed_base_and_preserves_old_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);sid='a'*64;write(root/'graph/candidate.json',{});signature=digest((root/'graph/candidate.json').read_bytes())
            write(root/'control/reassessments.json',[{'analysis_fingerprint':'old','reason':'Older baseline'}]);old=root/'control/dependency-revisions/old.json';write(old,{'old':'retained'})
            receipt=root/'outputs/reviewed-assemblies'/sid/'receipt.json';write(receipt,dict(contract='reviewed-primary-assembly-v1',stage_id=sid,snapshot_sha256=signature))
            write(root/'control/reviewed-primary-active.json',dict(stage_id=sid,receipt_sha256=digest(receipt.read_bytes())))
            write(root/'proposals/reconciliation.json',{'document':{'links':[]}});write(root/'control/reconciliation-batches.json',{'tasks':[],'residual_tasks':[]});write(root/'outputs/semantic-review.json',{'snapshot_sha256':signature,'defects':[]});write(root/'outputs/resolution-receipt.json',{'decisions':[]})
            path=delta.checkpoint(root)
            self.assertNotEqual(old,path);self.assertEqual(sid,read(path)['revision']['reviewed_stage']);self.assertEqual({'old':'retained'},read(old))
            write(root/'graph/candidate.json',{'after':'activation'})
            self.assertEqual(path,delta.checkpoint(root))

    def test_inherited_approved_topology_is_not_counted_as_new_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);original=root/'original.json';write(original,{'claims':[],'document':{'nodes':[{'id':'old'}],'edges':[]}})
            write(root/'control/extraction-tasks.json',[{'name':'intended_1','output':str(original)}])
            value={'claims':[],'document':{'nodes':[{'id':'old'},{'id':'added'}],'edges':[]}}
            graphs={}
            for name,prefix in [('intended_1','intended_1:'),('intended','intended:intended_1::')]:
                graph=nx.DiGraph();graph.add_nodes_from([prefix+'old',prefix+'added']);graphs[name]=graph
            with patch('onboarding.reviewed_activation.overlays',return_value={'intended_1':value}):
                allowed=delta.reviewed_additions(root,SimpleNamespace(graphs=graphs))
            self.assertTrue(all(not b['nodes'] and not b['edges'] for b in allowed.values()))

    def test_proven_resolved_old_finding_stays_retained_until_a_new_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'graph/candidate.json',{});signature=digest((root/'graph/candidate.json').read_bytes());checkpoint=root/'checkpoint.json';write(checkpoint,{})
            links=[{'id':x,'claim_ids':[x],'source_refs':['intended:'+x],'target_refs':[]} for x in ('a','b')];original={'name':'completed_original'}
            write(root/'control/reconciliation-batches.json',dict(mode='dependency-delta-v1',primary_sha256=signature,tasks=[original],affected_ids=['a'],changed_claim_ids=[],retained_comparisons=1))
            write(root/'outputs/semantic-review.json',{'defects':[]});write(root/'control/semantic-review-reuse.json',{'rows':[{'review':dict(kind='comparison',id='traceability:b',verdict='defect')}]})
            for suffix in ('primary','claims'):write(root/'control/dependency-revisions'/(signature+'-'+suffix+'.json'),{})
            write(root/'evidence/capture.json',{})
            prior=dict(reconciliation={'document':{'links':links}},revision={'reason':'Current reviewed base'},semantic_review={'defects':[],'reviews':[dict(kind='comparison',id='traceability:b',verdict='supported')]})
            with patch.object(delta,'validate_checkpoint',return_value=prior):
                self.assertEqual([original],delta.tasks(root,{'instructions':'Exact scoped comparison','schema':{}},checkpoint))
                write(root/'outputs/semantic-review.json',{'defects':[dict(kind='comparison',id='traceability:b',reason='New source-supported failure')]})
                tasks=delta.tasks(root,{'instructions':'Exact scoped comparison','schema':{}},checkpoint)
                self.assertEqual(2,len(tasks));self.assertEqual(original,tasks[0]);self.assertEqual(['b'],read(tasks[1]['inputs'][0])['assigned_ids'])
