import tempfile
import unittest
from pathlib import Path
from onboarding import jobs
from onboarding.common import write,read,digest
from onboarding.documentation import import_document
from onboarding.published import artifact_path


class DocumentImport(unittest.TestCase):
    def test_import_is_retained_idempotent_and_preserves_frozen_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            data=Path(temp)/'data';job=jobs.create(data,dict(name='fixture',boundary='fixture',sources=[dict(type='git',location='https://github.com/example/repo')]))
            root=Path(job['workspace']);write(root/'evidence/capture.json',dict(records=[],baselines={}))
            original=(root/'evidence/capture.json').read_bytes()
            file=Path(temp)/'Glossary.md';file.write_text('# Glossary\n\n| Acronym | Meaning | Notes | Source |\n|---|---|---|---|\n| ABC | A supplied meaning | Conditional | [Page](https://docs.example/page) |\n\n## Notes, gaps and conflicts\n- ABC has another historical meaning.\n')
            first=import_document(data,job['id'],str(file));second=import_document(data,job['id'],str(file))
            self.assertEqual(first['source']['id'],second['source']['id']);self.assertEqual(first['glossary_entries'],1)
            self.assertEqual((root/'evidence/capture.json').read_bytes(),original)
            self.assertEqual(len(jobs.job_root(data,job['id'])[1]['sources']),2)
            file.unlink();self.assertTrue(Path(first['source']['location']).is_file())
            glossary=read(root/'outputs/glossary.json');entry=glossary['entries'][0]
            self.assertEqual(entry['meaning'],'A supplied meaning');self.assertEqual(entry['notes'],'Conditional')
            self.assertEqual(entry['source_links'][0]['uri'],'https://docs.example/page')
            self.assertIn('historical',glossary['notes'][0]['text'])
            self.assertEqual(digest(artifact_path(root,entry['source']['local_path']).read_bytes()),entry['source']['sha256'])
