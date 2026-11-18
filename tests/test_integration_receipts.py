import tempfile
import unittest
from pathlib import Path
from onboarding import jobs, integration, query_receipts
from onboarding.common import write, digest


class IntegrationReceiptTests(unittest.TestCase):
    def test_claimed_tool_calls_and_parser_errors_do_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp);job=jobs.create(data,{'name':'Synthetic receipt test','boundary':'Synthetic transport audit only','sources':[{'type':'local','location':__file__}]})
            root=Path(job['workspace']);raw=b'synthetic hash fixture only; not an accepted graph'
            (root/'graph').mkdir();(root/'graph/graph.json').write_bytes(raw)
            signature=digest(raw)
            write(root/'control/mcp-probe.json',{'started_at':'2000-01-01','snapshot_sha256':signature})
            write(root/'proposals/mcp_probe.json',{'checks':{k:'claimed success' for k in integration.REQUIRED}})
            with self.assertRaisesRegex(ValueError,'incomplete'): integration.verify(data,job['id'])
            for tool in integration.REQUIRED:
                query_receipts.record(data,{'job_id':job['id']},tool,result={'snapshot_sha256':signature})
            query_receipts.record(data,{'job_id':job['id'],'query':'CREATE (:Evidence {id:"fixture"})'},'cypher',error=ValueError('Parser error'))
            with self.assertRaisesRegex(ValueError,'incomplete'): integration.verify(data,job['id'])
            query_receipts.record(data,{'job_id':job['id'],'query':'CREATE (:Evidence {id:"fixture"})'},'cypher',error=ValueError('Cannot execute write operations in a read-only database'))
            self.assertTrue(integration.verify(data,job['id'])['passed'])

    def test_stale_probe_requires_real_rejection_and_verified_recovery_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp);job=jobs.create(data,{'name':'Synthetic freshness test','boundary':'Synthetic transport audit only','sources':[{'type':'local','location':__file__}]})
            root=Path(job['workspace']);(root/'graph').mkdir();raw=b'synthetic signature fixture, never accepted';(root/'graph/graph.json').write_bytes(raw);signature=digest(raw)
            write(root/'control/mcp-stale-probe.json',{'started_at':'2000-01-01','rebuilt_at':'2000-01-01','phase':'rebuilt','snapshot_sha256':signature})
            with self.assertRaisesRegex(ValueError,'unproven'):integration.verify_stale(data,job['id'])
            query_receipts.record(data,{'job_id':job['id'],'query':'MATCH (n) RETURN n'},'cypher',error=ValueError('Parser error'))
            with self.assertRaisesRegex(ValueError,'unproven'):integration.verify_stale(data,job['id'])
            query_receipts.record(data,{'job_id':job['id'],'query':'MATCH (n) RETURN n'},'cypher',error=RuntimeError('Kuzu index is stale; rebuild it from the NetworkX JSON store'))
            self.assertTrue(integration.verify_stale(data,job['id'])['passed'])
            write(root/'outputs/mcp-stale-rebuild.json',{'source_sha256':signature,'verification':{'passed':True}})
            with self.assertRaisesRegex(ValueError,'unproven'):integration.verify_recovery(data,job['id'])
            query_receipts.record(data,{'job_id':job['id'],'query':'MATCH (n) RETURN n'},'cypher',result={'snapshot_sha256':signature})
            self.assertTrue(integration.verify_recovery(data,job['id'])['passed'])
