import unittest
from pathlib import Path
import test_invariants as fixture
from onboarding import jobs,model,integration
from onboarding.common import write,digest
from onboarding.graphlib.cypher import export_index,execute


class StaleIndexProbeTests(unittest.TestCase):
    setUp=fixture.Invariants.setUp

    def test_real_index_is_stale_without_editing_accepted_graph_then_rebuilds(self):
        data=self.root/'data';job=jobs.create(data,{'name':'Synthetic index fixture','boundary':'Synthetic fixture only','sources':[{'type':'local','location':__file__}]});root=Path(job['workspace'])
        store=model.build(root,[self.proposal],self.claims,{})
        model.accept(root,store,{'passed':True})
        graph=root/'graph/graph.json';before=graph.read_bytes();index=root/'graph/index/graph.kuzu'
        export_index(graph,index)
        write(root/'outputs/mcp-integration.json',{'passed':True,'snapshot_sha256':digest(before)})
        tasks=integration.stale_tasks(data,job['id']);self.assertEqual(1,len(tasks))
        self.assertEqual(before,graph.read_bytes())
        with self.assertRaisesRegex(RuntimeError,'index is stale'):execute('MATCH (n:Evidence) RETURN count(n)',graph,index)
        receipt=integration.rebuild_probe_index(data,job['id'])
        self.assertTrue(receipt['verification']['passed'])
        self.assertEqual(before,graph.read_bytes())
        self.assertEqual(1,execute('MATCH (n:Evidence) RETURN count(n)',graph,index)['row_count'])
