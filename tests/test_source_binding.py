import hashlib
import tempfile
import unittest
from pathlib import Path
from onboarding.source_binding import bind
from onboarding.common import digest


class CodeIdentityBindingTests(unittest.TestCase):
    def test_compact_identity_is_bound_but_wrong_baseline_or_excerpt_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);raw=b'void Worker::run() {\n    return;\n}\n';file=root/'captured.cpp';file.write_bytes(raw);commit='1'*40
            baseline={'source_id':'source_1','commit':commit,'captured_at':'2026-10-16T00:00:00Z','local_path':'.','capture_kind':'pinned-files','files':{'worker.cpp':{'local_path':'captured.cpp','commit':commit,'sha256':digest(raw),'git_blob_sha':hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()}}}
            cap={'records':[],'baselines':{'https://example.test/repository':baseline}}
            source={'source_id':'source_1','version':commit,'path':'worker.cpp','line_start':1,'line_end':3,'excerpt_sha256':digest(raw),'symbol':'Worker::run'}
            result,receipts=bind(root,{'sources':[source]},cap);bound=result['sources'][0]
            self.assertEqual('https://example.test/repository',bound['repository']);self.assertEqual('Worker::run',bound['locator']);self.assertEqual(commit,bound['commit']);self.assertEqual(1,len(receipts));self.assertNotIn('repository',source)
            for mutation in ({'version':'2'*40},{'repository':'https://other.test/repo'},{'excerpt':'absent code'}):
                with self.subTest(mutation=mutation),self.assertRaises((ValueError,KeyError)):bind(root,{'sources':[dict(source,**mutation)]},cap)

    def test_document_timestamp_binding_requires_unique_exact_verified_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);raw=b'Exact warning';(root/'page').write_bytes(raw)
            record={'source_id':'docs','uri':'https://example.test/pages/12','version':'3','local_path':'page','sha256':digest(raw),'retrieved_at':'2026-10-16T00:00:00Z'}
            cap={'records':[record],'baselines':{}};source={'source_id':'docs','uri':record['uri'],'version':'3','locator':'warning','excerpt':'Exact warning'}
            result,receipts=bind(root,{'sources':[source]},cap)
            self.assertEqual(record['retrieved_at'],result['sources'][0]['retrieved_at']);self.assertEqual(['retrieved_at'],receipts[0]['bound_identity_fields'])
            with self.assertRaisesRegex(ValueError,'Exact documentation excerpt'):bind(root,{'sources':[dict(source,excerpt='Wrong')]},cap)
            with self.assertRaisesRegex(ValueError,'one timestamped capture'):bind(root,{'sources':[source]},dict(cap,records=[record,dict(record)]))
