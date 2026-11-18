import tempfile
import unittest
from pathlib import Path
import networkx as nx
from onboarding.common import write
from onboarding.history_tools import timeline


class TimelineTests(unittest.TestCase):
    def test_chronology_filters_pagination_and_bounded_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);g=nx.DiGraph();g.graph['window']={'baselines':{'a':'sha','b':'sha','c':'sha'}}
            for identity,repo,date in [('older','a','2026-10-01T12:00:00Z'),('latest','b','2026-10-02T01:00:00+02:00'),('middle','a','2026-10-01T23:30:00Z'),('undated','a',None)]:
                g.add_node(identity,kind='need',repository=repo,author='person-a' if repo=='a' else 'person-b',merged_at=date,title='Logging '+identity,body='x'*5000,commits=['sha'],requirements=[dict(key='T-1',uri='https://tickets/T-1',data={'fields':{'summary':'Ticket summary','description':'large hidden payload'}})])
            g.add_node('file',kind='file',path='src/log.cpp');g.add_edge('middle','file')
            write(root/'history/need-change.json',nx.node_link_data(g,edges='edges'))
            first=timeline(root,limit=2)['result']
            self.assertEqual([x['id'] for x in first['items']],['middle','latest'])
            self.assertEqual(first['next_offset'],2);self.assertEqual(first['total'],4)
            self.assertEqual(first['items'][0]['files'],['src/log.cpp'])
            self.assertEqual(first['items'][0]['file_count'],1)
            self.assertTrue(first['items'][0]['body_truncated'])
            self.assertNotIn('description',first['items'][0]['tickets'][0])
            second=timeline(root,offset=2,limit=2)['result']
            self.assertEqual([x['id'] for x in second['items']],['older','undated'])
            self.assertIsNone(second['next_offset'])
            filtered=timeline(root,repository='a',text='MIDDLE')['result']
            self.assertEqual(filtered['matched'],1);self.assertEqual(filtered['total'],4)
            self.assertEqual(filtered['repositories'],['a','b','c'])
            self.assertEqual(timeline(root,repository='c')['result']['matched'],0)
            self.assertEqual(filtered['contributor_scope'],3)
            self.assertEqual(filtered['contributors'],[{'name':'person-a','pull_requests':3,'identity_state':'github-handle'}])

    def test_ai_paths_do_not_treat_generic_github_assets_as_ai_evidence(self):
        from onboarding.repository_signals import asset_kind,scan
        from unittest.mock import patch
        self.assertIsNone(asset_kind('.github/workflows/build.yml'))
        self.assertIsNone(asset_kind('src/claude_adapter.cpp'))
        self.assertEqual(asset_kind('.github/copilot-instructions.md'),'GitHub Copilot instructions')
        self.assertEqual(asset_kind('.kiro/steering/project.md'),'Kiro project assets')
        self.assertEqual(asset_kind('docs/CLAUDE.md'),'Claude project assets')
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);write(root/'evidence/capture.json',dict(baselines={'https://github.com/test/repo':dict(commit='a'*40,local_path='repo')}))
            with patch('onboarding.repository_signals.command',return_value='README.md\n.github/workflows/build.yml\nCLAUDE.md\n') as command:
                result=scan(root);row=result['repositories'][0]
                self.assertEqual(len(row['assets']),1)
                self.assertIn('/blob/'+'a'*40+'/CLAUDE.md',row['assets'][0]['uri'])
                self.assertEqual(command.call_args.args[0][-1],'a'*40)
            with patch('onboarding.repository_signals.command',side_effect=RuntimeError('Missing object')):
                self.assertEqual(scan(root)['repositories'][0]['state'],'unavailable')
