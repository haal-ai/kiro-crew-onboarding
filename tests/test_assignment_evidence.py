import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding.common import read, write, digest
from onboarding.evidence import verify_source
from onboarding import review


class AssignmentEvidenceTests(unittest.TestCase):
    def fixture(self, root):
        raw=root/'evidence/raw/doc';raw.parent.mkdir(parents=True);raw.write_text('Captured page body')
        record=dict(source_id='docs',source_type='confluence',uri='https://example.test/pages/1',version='2',sha256=digest(raw.read_bytes()),local_path=str(raw.relative_to(root)),owner='source owner')
        shard=root/'evidence/shards/intended_1.json';write(shard,[record])
        task=dict(name='intended_1',inputs=[str(shard)],input_hashes={str(shard):digest(shard.read_bytes())})
        write(root/'control/extraction-tasks.json',[task])
        source=dict(source_id='docs',uri=str(shard),version=digest(shard.read_bytes()),locator='Complete assigned document inventory',retrieved_at='2026-10-16T00:00:00Z')
        return source,record,task

    def test_exact_native_inventory_proves_only_document_assignment_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source,record,task=self.fixture(root)
            with patch.object(review,'attest_review_transport',return_value=dict(spawn_id='original-native')) as attest:
                proof=verify_source(source,root,[record],{})
            attest.assert_called_once_with(root,task,allow_archived_inputs=True)
            self.assertEqual('native-assignment-inventory',proof['evidence_kind'])
            self.assertEqual(1,proof['documents'])
            self.assertIn('not upstream body, implementation or completion proof',proof['scope'])

    def test_rejects_tampering_wrong_source_unbound_or_non_native_inventory(self):
        for case in ('hash','source','binding','capture','raw','duplicate','repository','native','excerpt'):
            with self.subTest(case=case),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);source,record,task=self.fixture(root);shard=Path(source['uri'])
                if case=='hash':source['version']='a'*64
                if case=='source':source['source_id']='other'
                if case=='binding':write(root/'control/extraction-tasks.json',[])
                if case=='capture':record=dict(record,owner='different owner')
                if case=='raw':(root/record['local_path']).write_text('Changed body')
                if case in ('duplicate','repository'):
                    rows=read(shard)
                    if case=='duplicate':rows+=rows
                    else:rows[0]['source_type']='git'
                    write(shard,rows);source['version']=digest(shard.read_bytes());task['input_hashes'][str(shard)]=source['version'];write(root/'control/extraction-tasks.json',[task])
                if case=='excerpt':source['excerpt']='Invented inventory text'
                with patch.object(review,'attest_review_transport',side_effect=ValueError('No native receipt') if case=='native' else None,return_value={}):
                    with self.assertRaises(ValueError):verify_source(source,root,[record],{})
