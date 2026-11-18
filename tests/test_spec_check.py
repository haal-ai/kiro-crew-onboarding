import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import networkx as nx
from onboarding import jobs
from onboarding.common import capture,write,read
from onboarding.need_assist import prepare,history_requirements
from onboarding.spec_check import select,assess


class OptionalSpecification(unittest.TestCase):
    def test_historical_jira_has_separate_hash_bound_authority(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);value={'fields':{'description':'Validate the release version'}}
            source=capture(root,json.dumps(value),dict(source_type='jira',uri='https://jira.example/browse/TEAM-1'))
            requirement=dict(key='TEAM-1',provenance='jira-requirement',uri=source['uri'],evidence=source,data=value)
            evidence={};gaps=[];ids=history_requirements(root,evidence,dict(requirements=[requirement]),gaps)
            self.assertEqual(len(ids),1);self.assertFalse(gaps)
            self.assertEqual(evidence[ids[0]]['provenance'],'jira-requirement')
            self.assertTrue(evidence[ids[0]]['graph_derived'])
            item=dict(code_position='Validation',code_evidence_ids=['code'],document_position='Required validation',document_evidence_ids=ids,classification='aligned',reason='Configuration only',owner='solution-owner',human_review=True)
            self.assertTrue(assess([item],dict(evidence,code={'provenance':'code-observation'}))[0]['source_check_passed'])
            source['sha256']='0'*64
            self.assertEqual(history_requirements(root,{},dict(requirements=[requirement]),gaps),[])
            self.assertIn('changed',gaps[-1]['reason'])

    def test_explicit_document_selection_does_not_promote_local_code_to_spec(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            code=capture(root,'void version() {}',dict(source_type='local',title='version.cpp',source_path='/source/version.cpp',uri='/source/version.cpp'))
            page=capture(root,json.dumps({'body':{'storage':{'value':'<p>The version must be validated before release.</p>'}}}),dict(source_type='confluence',title='Release specification',uri='https://docs.example/spec',version='3'))
            evidence,gaps=select(root,{'records':[code,page]},'release version')
            self.assertEqual(len(evidence),1);self.assertFalse(gaps)
            self.assertEqual(next(iter(evidence.values()))['source']['version'],'3')

    def test_agreement_needs_both_positions_and_different_authorities(self):
        evidence={'code':{'provenance':'code-observation'},'doc':{'provenance':'document-position'}}
        item=dict(code_position='Actual validation',code_evidence_ids=['code'],document_position='Validation required',document_evidence_ids=['doc'],classification='aligned',reason='Scoped correspondence only',owner='solution-owner',human_review=True)
        self.assertTrue(assess([item],evidence)[0]['source_check_passed'])
        self.assertFalse(assess([dict(item,document_evidence_ids=[])],evidence)[0]['source_check_passed'])
        self.assertFalse(assess([dict(item,code_evidence_ids=['doc'])],evidence)[0]['source_check_passed'])
        self.assertFalse(assess([dict(item,human_review=False)],evidence)[0]['source_check_passed'])

    def test_spec_is_off_unless_requested_and_missing_docs_remain_a_gap(self):
        with tempfile.TemporaryDirectory() as temp:
            job=jobs.create(temp,dict(name='fixture',boundary='synthetic only',sources=[dict(type='git',location='https://github.com/example/test')]))
            root=Path(job['workspace']);write(root/'history/need-change.json',nx.node_link_data(nx.DiGraph(),edges='edges'));write(root/'evidence/capture.json',dict(records=[],baselines={}))
            with patch('onboarding.spec_check.select',side_effect=AssertionError('Unrequested spec read')):plain=prepare(temp,job['id'],'check version')
            self.assertNotIn('specification_comparisons',plain['task']['schema'])
            requested=prepare(temp,job['id'],'check version',spec_check=True)
            self.assertNotEqual(plain['id'],requested['id'])
            packet=read(requested['packet']);self.assertTrue(packet['spec_check']);self.assertTrue(packet['gaps'])
            self.assertIn('specification_comparisons',requested['task']['schema'])


if __name__=='__main__':unittest.main()
