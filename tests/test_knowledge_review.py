import copy
import tempfile
import unittest
from pathlib import Path
import networkx as nx
from onboarding import jobs,knowledge_review as kr
from onboarding.common import read,write,digest
from onboarding.service import mcp_dispatch
from onboarding.history_tools import timeline,search
from onboarding.solution_client import SolutionClient


class KnowledgeReview(unittest.TestCase):
    def fixture(self,tmp):
        job=jobs.create(tmp,dict(name='Example',boundary='Service code',code_dfd=True,sources=[dict(type='git',location='https://github.com/example/service')]))
        root=Path(job['workspace'])
        write(root/'outputs/glossary.json',dict(entries=[dict(term='ABC',meaning='Original meaning',section='Components',source={'source_id':'doc','uri':'https://example/glossary'},locator='row')]))
        write(root/'outputs/practices-current.json',dict(directory='outputs/practices/example'))
        write(root/'outputs/practices/example/practices.json',dict(established=[dict(id='p1',rule='Log a useful context',applicability='Actions',rationale='Observation',currency='follow-when-touching',review_status='verified',sources=[dict(uri='https://example/code',path='main.cpp')])],gaps=[]))
        graph=nx.MultiDiGraph();graph.add_node('a',kind='process',label='Sender',repository='A',claim_ids=[]);graph.add_node('b',kind='process',label='Receiver',repository='B',claim_ids=[])
        gap=dict(source='a',destination='b',label='Orders',reason='Receiver not established')
        graph.graph.update(baselines={'A':{'commit':'a'*40},'B':{'commit':'b'*40}},claims={},gaps=[gap],reconciliation={'reviewed':True,'unresolved':[gap]})
        write(root/'outputs/architecture-current.json',dict(directory='outputs/architecture/example',gaps=[gap],reconciliation={'reviewed':True}))
        write(root/'outputs/architecture/example/architecture.json',nx.node_link_data(graph,edges='edges'))
        history=nx.DiGraph();history.add_node('need:1',kind='need',title='Technical change',repository='https://github.com/example/service',body='',merged_at='2026-10-17T00:00:00Z',uri='https://github.com/example/service/pull/1')
        write(root/'history/need-change.json',nx.node_link_data(history,edges='edges'))
        return job,root

    def act(self,tmp,job,kind,action,changes=None,entry=None,revision=None):
        cat=kr.catalog(tmp,job['id'],kind);entry=entry or cat['entries'][0]
        return kr.save(tmp,job['id'],kind,entry['id'],action,entry['base_sha256'],cat['revision'] if revision is None else revision,changes=changes,note='Reviewed in context',actor='test-user')

    def test_confirm_edit_remove_restore_keep_originals_and_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            job,root=self.fixture(tmp);path=root/'outputs/glossary.json';original=path.read_bytes()
            self.act(tmp,job,'glossary','confirm')
            self.assertEqual(kr.view(tmp,job['id'],'glossary')['entries'][0]['human_review']['action'],'confirm')
            self.act(tmp,job,'glossary','edit',dict(meaning='Clearer definition'))
            self.assertEqual(mcp_dispatch('documentation_glossary',{'job_id':job['id']},tmp)['result']['entries'][0]['meaning'],'Clearer definition')
            self.act(tmp,job,'glossary','remove')
            self.assertFalse(kr.view(tmp,job['id'],'glossary')['entries'])
            self.assertTrue(kr.catalog(tmp,job['id'],'glossary')['entries'][0]['removed'])
            self.act(tmp,job,'glossary','restore')
            self.assertEqual(kr.view(tmp,job['id'],'glossary')['entries'][0]['meaning'],'Original meaning')
            self.assertEqual(path.read_bytes(),original)
            events=kr.journal(root)['events'];self.assertEqual([e['action'] for e in events],['confirm','edit','remove','restore'])
            self.assertTrue(all(e['actor']=='test-user' for e in events))

    def test_correction_survives_reanalysis_and_changed_sources_require_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            job,root=self.fixture(tmp);path=root/'outputs/glossary.json'
            self.act(tmp,job,'glossary','edit',dict(meaning='User explanation'))
            value=read(path);write(path,value)
            self.assertFalse(kr.view(tmp,job['id'],'glossary')['entries'][0]['human_review']['needs_review'])
            value['entries'][0]['meaning']='New extraction';write(path,value)
            result=kr.view(tmp,job['id'],'glossary')['entries'][0]
            self.assertEqual(result['meaning'],'User explanation');self.assertTrue(result['human_review']['needs_review'])
            self.act(tmp,job,'glossary','confirm')
            self.assertFalse(kr.view(tmp,job['id'],'glossary')['entries'][0]['human_review']['needs_review'])

    def test_concurrent_edits_stale_sources_and_evidence_changes_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            job,root=self.fixture(tmp);entry=kr.catalog(tmp,job['id'],'glossary')['entries'][0]
            self.act(tmp,job,'glossary','confirm')
            with self.assertRaisesRegex(ValueError,'while you were editing'):self.act(tmp,job,'glossary','edit',dict(meaning='Other'),revision=0)
            value=read(root/'outputs/glossary.json');value['entries'][0]['meaning']='Changed';write(root/'outputs/glossary.json',value)
            with self.assertRaisesRegex(ValueError,'Source information changed'):self.act(tmp,job,'glossary','edit',dict(meaning='Other'),entry=entry)
            with self.assertRaisesRegex(ValueError,'evidence and identities'):self.act(tmp,job,'practice','edit',dict(sources='fabricated evidence'))

    def test_practice_user_wording_is_not_recertified_as_code_verified(self):
        with tempfile.TemporaryDirectory() as tmp:
            job,root=self.fixture(tmp);source=(root/'outputs/practices/example/practices.json').read_bytes()
            self.act(tmp,job,'practice','edit',dict(rule='Log the reservation identifier'))
            client=SolutionClient(tmp,job['id']);entry=client.practice_details('p1')['practice']
            self.assertEqual(entry['rule'],'Log the reservation identifier')
            self.assertFalse(entry['human_review']['code_verified']);self.assertEqual(entry['review_status'],'user-edited-not-reverified')
            self.assertTrue(client.practice_search()['practices'][0]['human_review'])
            self.act(tmp,job,'practice','remove')
            self.assertFalse(client.practice_search()['practices'])
            self.assertEqual((root/'outputs/practices/example/practices.json').read_bytes(),source)

    def test_confirmed_connection_is_explicit_human_topology_and_can_be_restored(self):
        with tempfile.TemporaryDirectory() as tmp:
            job,root=self.fixture(tmp);path=root/'outputs/architecture/example/architecture.json';original=path.read_bytes()
            self.act(tmp,job,'connection','confirm')
            value=kr.view(tmp,job['id'],'connection');edge=value['edges'][0]
            self.assertEqual(edge['evidence_kind'],'user-confirmed');self.assertFalse(edge['code_verified']);self.assertFalse(edge['claim_ids'])
            self.assertFalse(value['graph']['reconciliation']['unresolved'])
            client=SolutionClient(tmp,job['id']);self.assertEqual(len(client.code_dfd()['result']['edges']),1)
            self.assertFalse(client.code_dfd()['dfd']['gaps'])
            self.act(tmp,job,'connection','restore')
            self.assertFalse(kr.view(tmp,job['id'],'connection')['edges'])
            self.assertEqual(path.read_bytes(),original)

    def test_connection_without_known_endpoints_does_not_invent_an_arrow(self):
        with tempfile.TemporaryDirectory() as tmp:
            job,root=self.fixture(tmp);self.act(tmp,job,'connection','edit',dict(destination='unknown service'))
            self.act(tmp,job,'connection','confirm')
            value=kr.view(tmp,job['id'],'connection')
            self.assertFalse(value['edges']);self.assertTrue(value['graph']['reconciliation']['user_confirmed_connections'][0]['topology_note'])

    def test_change_explanation_type_search_removal_and_restore_reach_mate(self):
        with tempfile.TemporaryDirectory() as tmp:
            job,root=self.fixture(tmp);path=root/'history/need-change.json';original=path.read_bytes()
            old=timeline(root)['enrichment_sha256']
            self.act(tmp,job,'change','edit',dict(title='Protect empty bookings',summary='Avoid an error when the booking is empty',change_type='fix'))
            result=timeline(root,change_type='fix')
            self.assertNotEqual(result['enrichment_sha256'],old)
            item=result['result']['items'][0];self.assertEqual(item['title'],'Protect empty bookings');self.assertEqual(item['classification']['certainty'],'user-confirmed')
            self.assertIn('empty',item['outcome_summary'])
            self.assertEqual(search(root,'empty bookings')['matches'][0]['id'],'need:1')
            self.act(tmp,job,'change','remove')
            self.assertFalse(timeline(root)['result']['items']);self.assertFalse(search(root,'empty bookings')['matches'])
            self.act(tmp,job,'change','restore')
            self.assertEqual(timeline(root)['result']['items'][0]['title'],'Technical change')
            self.assertEqual(path.read_bytes(),original)

    def test_missing_source_items_keep_audited_orphan_reviews(self):
        with tempfile.TemporaryDirectory() as tmp:
            job,root=self.fixture(tmp);self.act(tmp,job,'glossary','remove')
            write(root/'outputs/glossary.json',dict(entries=[]))
            cat=kr.catalog(tmp,job['id'],'glossary')
            self.assertTrue(cat['orphaned_reviews']);self.assertEqual(kr.journal(root)['revision'],1)


if __name__=='__main__':unittest.main()
