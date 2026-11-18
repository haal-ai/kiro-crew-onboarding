import tempfile
import unittest
from pathlib import Path
import networkx as nx
from onboarding.common import write,read,digest
from onboarding.change_enrichment import classify,packet,save_assessment,enrich
from onboarding.history_tools import timeline
from onboarding.history import repo_id


class ChangeEnrichmentTests(unittest.TestCase):
    def setup_history(self, root):
        repo='https://github.com/example/inventory';sha='a'*40
        graph=nx.DiGraph();graph.graph['window']={'since':'2026-01-01','until':'2026-11-01'}
        graph.add_node('one',kind='need',repository=repo,pr_number=1,uri=repo+'/pull/1',
                       title='[TECHNICAL] Protect when empty',body='Avoid failing on an empty response.',
                       commits=[sha],merged_at='2026-10-01T00:30:00+02:00',labels=[],requirements=[])
        graph.add_node('two',kind='need',repository=repo,pr_number=2,uri=repo+'/pull/2',
                       title='Correct error',body='',commits=[],merged_at='2026-09-29T12:00:00Z',
                       requirements=[dict(uri='https://tickets/BUG-1',data={'fields':{'issuetype':{'name':'Bug'},'summary':'Empty responses crash the reader'}})])
        write(root/'history/need-change.json',nx.node_link_data(graph,edges='edges'))
        write(root/'history/details'/repo_id(repo)/(sha+'.json'),dict(sha=sha,complete=True,raw_evidence=[],files=[
            dict(filename='reader.py',patch='@@ -1 +1,2 @@\n+if response is None:\n+    return None\n read(response)',status='modified')]))
        return repo,sha

    def test_title_hints_do_not_become_supported_fix(self):
        v=classify([dict(id='title',kind='title',text='[PRELOAD] Correct error when empty',uri='pr')])
        self.assertEqual(v['type'],'unknown');self.assertEqual(len(v['title_hints']),1)
        v=classify([dict(id='body',kind='description',text='- [ ] Bug fix\n- [ ] Feature',uri='pr')])
        self.assertEqual(v['type'],'unknown')

    def test_declarations_conflict_without_false_certainty(self):
        v=classify([dict(id='a',kind='label',text='type: bug',uri='pr'),dict(id='b',kind='label',text='feature',uri='pr')])
        self.assertEqual(v['type'],'mixed');self.assertEqual(v['certainty'],'conflicting')
        v=classify([dict(id='body',kind='description',text='- [x] Bug fix',uri='pr')])
        self.assertEqual(v['type'],'fix');self.assertEqual(v['certainty'],'declared')

    def test_typed_and_date_queries_preserve_unknowns_and_use_utc(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);self.setup_history(root)
            result=timeline(root,change_type='fix')['result']
            self.assertEqual([r['id'] for r in result['items']],['two'])
            self.assertEqual(result['unclassified_in_scope'],1)
            self.assertEqual(result['unclassified_newest'][0]['id'],'one')
            self.assertEqual(result['unclassified_newer_than_last_match'],1)
            self.assertIn('absence of newer fix changes is not established',result['scope_notice'])
            self.assertEqual(result['items'][0]['change_type'],'fix')
            self.assertEqual(timeline(root,change_type='unknown')['result']['matched'],1)
            self.assertEqual(timeline(root,since='2026-10-01',until='2026-10-31')['result']['matched'],0)
            with self.assertRaises(ValueError):timeline(root,since='2026-10-31',until='2026-10-01')

    def test_assessment_needs_patch_evidence_and_exact_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);self.setup_history(root);p=packet(root,'one')
            args=dict(change_id='one',evidence_sha256=p['evidence_sha256'],change_type='fix',
                      summary='Skip absent responses before reading them.',rationale='The guard returns before read(response).')
            with self.assertRaises(ValueError):save_assessment(root,**args,citations=[dict(source_id='pr:title',quote=p['title'])])
            with self.assertRaises(ValueError):save_assessment(root,**args,citations=[dict(source_id=p['files'][0]['source_id'],quote='+made_up_code()')])
            good=[dict(source_id=p['files'][0]['source_id'],quote='+if response is None:\n+    return None')]
            with self.assertRaises(ValueError):save_assessment(root,**dict(args,evidence_sha256='stale'),citations=good)
            before=(root/'history/need-change.json').read_bytes()
            saved=save_assessment(root,**args,citations=good)
            self.assertEqual(saved['certainty'],'assessed');self.assertFalse(saved['independently_reviewed'])
            result=timeline(root,change_type='fix')['result']
            self.assertEqual([r['id'] for r in result['items']],['one','two'])
            self.assertNotIn('quote',result['items'][0]['assessment']['citations'][0])
            self.assertNotIn('patch',result['items'][0])
            self.assertEqual(before,(root/'history/need-change.json').read_bytes())
            save_assessment(root,**args,citations=good)
            self.assertEqual(len(list((root/'history/change-assessment-history').glob('*/*.json'))),0)
            with self.assertRaises(ValueError):save_assessment(root,**dict(args,change_type='feature'),citations=good)
            self.assertEqual(enrich(root)['changes']['one']['classification']['type'],'fix')

    def test_changed_patch_invalidates_saved_interpretation(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);repo,sha=self.setup_history(root);p=packet(root,'one')
            save_assessment(root,'one',p['evidence_sha256'],'fix','Skip empty responses.','The guard avoids reading None.',
                            [dict(source_id=p['files'][0]['source_id'],quote='+if response is None:\n+    return None')])
            self.assertEqual(enrich(root)['changes']['one']['classification']['certainty'],'assessed')
            path=root/'history/details'/repo_id(repo)/(sha+'.json');value=read(path)
            value['files'][0]['patch']='different captured input';write(path,value)
            result=enrich(root)['changes']['one']
            self.assertEqual(result['classification']['type'],'unknown');self.assertIn('stale',result['assessment_gap'])

    def test_missing_patches_and_pagination_are_explicit(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);repo,sha=self.setup_history(root)
            path=root/'history/details'/repo_id(repo)/(sha+'.json');value=read(path)
            value['files'].append(dict(filename='binary.dat',status='modified'));write(path,value)
            first=packet(root,'one',file_limit=1)
            self.assertEqual(first['next_file_offset'],1)
            second=packet(root,'one',file_offset=1,file_limit=1)
            self.assertEqual(second['files'][0]['patch_state'],'missing')
            self.assertEqual(first['evidence_sha256'],second['evidence_sha256'])
            with self.assertRaises(ValueError):packet(root,'unrelated')
