import json
import tempfile
import unittest
from pathlib import Path
import networkx as nx
from onboarding import jobs
from onboarding.common import write,read
from onboarding.history_probe import prepare,CONTRACT


class InlineProbe(unittest.TestCase):
    def test_actual_call_arguments_are_inline_and_prior_probe_is_not_reused(self):
        with tempfile.TemporaryDirectory() as temp:
            job=jobs.create(temp,dict(name='test',boundary='test code',sources=[dict(type='git',location='https://github.com/example/test')]))
            root=Path(job['workspace']);graph=nx.DiGraph();graph.add_node('need:example/test#1',kind='need',title='Fix invalid context')
            write(root/'history/need-change.json',nx.node_link_data(graph,edges='edges'))
            write(root/'control/history-mcp-probe.json',{'snapshot_sha256':'old','required':[],'task':{'name':'old-probe'}})
            assigned=prepare(temp,job['id']);packet=read(assigned['inputs'][0])
            self.assertEqual(packet['contract'],CONTRACT)
            self.assertEqual(packet['tool_arguments']['history_neighbors'],{'job_id':job['id'],'node_id':'need:example/test#1'})
            self.assertEqual(packet['tool_arguments']['history_search']['text'],'Fix invalid context')
            self.assertIn(json.dumps(packet,ensure_ascii=False),assigned['instructions'])
            self.assertEqual(prepare(temp,job['id']),assigned)
            write(root/'outputs/architecture-current.json',{'directory':'fixture'})
            write(root/'outputs/architecture-guide-current.json',{'directory':'guide-fixture'})
            updated=prepare(temp,job['id']);packet=read(updated['inputs'][0])
            self.assertEqual(packet['tool_arguments']['code_architecture']['view'],'overview')
            self.assertEqual(packet['follow_up_calls'][0]['arguments'],dict(job_id=job['id'],view='repository',repository='https://github.com/example/test'))
            self.assertNotEqual(updated['name'],assigned['name'])


if __name__=='__main__':unittest.main()
