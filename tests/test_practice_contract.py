import unittest
from onboarding import practices


class PracticeContractTests(unittest.TestCase):
    def entry(self):
        return dict(id='fixture',currency='follow-when-touching',scope='repository',rule='rule',applicability='scope',language='C++',category='API',sources=[])

    def test_string_canonical_example_has_actionable_error(self):
        with self.assertRaisesRegex(ValueError, 'canonical_example must be a complete citation object'):
            practices.validate([dict(self.entry(),canonical_example='file:12')],None,[],{})

    def test_incomplete_source_lists_missing_fields(self):
        with self.assertRaisesRegex(ValueError, 'source citation missing repository, commit'):
            practices.validate([dict(self.entry(),sources=[{'source_id':'source_1','path':'file','line_start':1,'line_end':1}])],None,[],{})

    def test_task_schema_shows_complete_canonical_citation(self):
        example=practices.TASK_SCHEMA['entries'][0]
        self.assertIsInstance(example['canonical_example'],dict)
        self.assertEqual(example['sources'][0],example['canonical_example'])


class VerifiedPracticeRenderingTests(unittest.TestCase):
    def test_v2_allows_a_separately_verified_canonical_example_without_waiving_recurrence(self):
        import hashlib,tempfile
        from pathlib import Path
        from onboarding.common import digest
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);repo='https://github.com/example/fixture';commit='a'*40;files={};citations=[]
            for index in range(4):
                name=str(index)+'.cpp';raw=b'class Example {};\n';target=root/name;target.write_bytes(raw)
                files[name]=dict(local_path=name,sha256=digest(raw),commit=commit,git_blob_sha=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest())
                citations.append(dict(source_id='source_1',repository=repo,commit=commit,version=commit,path=name,line_start=1,line_end=1,excerpt='class Example {};'))
            baselines={repo:dict(source_id='source_1',commit=commit,local_path='tree',capture_kind='pinned-files',files=files)}
            entry=dict(id='fixture',currency='follow-when-touching',scope='repository',repository=repo,rule='Class form',applicability='fixture only',language='C++',category='naming',sources=citations[:3],canonical_example=citations[3],review_status='llm-reviewed')
            with self.assertRaisesRegex(ValueError,'verified recurrence citation'):practices.validate([entry],root,[],baselines)
            result=practices.validate([entry],root,[],baselines,canonical_policy='verified-example');self.assertEqual(len(result['established']),1)
            self.assertIn('Canonical example:',(root/'outputs/practices.md').read_text())
            weak=practices.validate([dict(entry,sources=citations[:2])],root,[],baselines,canonical_policy='verified-example');self.assertFalse(weak['established'])
            bad=dict(entry,canonical_example=dict(citations[3],excerpt='invented'))
            with self.assertRaisesRegex(ValueError,'Code excerpt absent'):practices.validate([bad],root,[],baselines,canonical_policy='verified-example')

    def test_verified_pinned_lines_render_without_prepopulated_urls(self):
        import hashlib
        import tempfile
        from pathlib import Path
        from onboarding.common import digest
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);repo='https://github.com/example/fixture';commit='a'*40
            files={};sources=[]
            for index in range(3):
                name='file '+str(index)+'.cpp';raw=b'class Example {};\n';target=root/'raw'/name;target.parent.mkdir(exist_ok=True);target.write_bytes(raw)
                files[name]={'local_path':str(target.relative_to(root)),'sha256':digest(raw),'commit':commit,'git_blob_sha':hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()}
                sources.append({'source_id':'source_1','repository':repo,'commit':commit,'version':commit,'path':name,'line_start':1,'line_end':1,'excerpt':'class Example {};'})
            baselines={repo:{'source_id':'source_1','commit':commit,'local_path':'tree','capture_kind':'pinned-files','files':files}}
            entry=dict(id='fixture',currency='follow-when-touching',scope='repository',rule='Observed class form',applicability='fixture only',language='C++',category='naming',sources=sources,canonical_example=sources[0],review_status='llm-reviewed')
            result=practices.validate([entry],root,[],baselines)
            self.assertEqual(1,len(result['established']))
            self.assertIn('/blob/'+commit+'/file%200.cpp#L1-L1',(root/'outputs/practices.md').read_text())
            sources[0]['excerpt']='Absent text'
            with self.assertRaisesRegex(ValueError,'Code excerpt absent'):
                practices.validate([entry],root,[],baselines)
