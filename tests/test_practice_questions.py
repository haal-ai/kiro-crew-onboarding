import copy
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding.common import write,digest,read
from onboarding.practice_questions import validate_answers,assess_answers,prepare,report_path,published_guidance,source_followup_tasks,QUESTIONS


class DeveloperQuestionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.repo='https://github.com/example/service';self.commit='a'*40
        raw=b'def handle():\n    raise ValueError("bad input")\n';path=self.root/'raw/handler.py';path.parent.mkdir();path.write_bytes(raw)
        entry=dict(local_path='raw/handler.py',sha256=digest(raw),commit=self.commit,git_blob_sha=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest())
        self.capture=dict(records=[],baselines={self.repo:dict(source_id='source_1',commit=self.commit,local_path='tree',capture_kind='pinned-files',files={'handler.py':entry})})
        write(self.root/'evidence/capture.json',self.capture);write(self.root/'outputs/practices.json',{'established':[]})
        self.source=dict(source_id='source_1',version=self.commit,path='handler.py',line_start=1,line_end=2,excerpt='raise ValueError("bad input")')
        self.answer=dict(id='catching-errors',outcome='component-specific',answer='This handler propagates ValueError.',why='Caller handles invalid input.',applicability='This handler only',exceptions='Not a universal exception policy',example='Raise the specific error',sources=[self.source],search_scope=[dict(repository=self.repo,commit=self.commit,paths=['handler.py'])],not_examined='Other handlers and runtime routing')

    def test_one_scoped_example_can_support_guidance_without_a_frequency_quota(self):
        result=validate_answers(self.root,[self.answer],['catching-errors'])
        self.assertEqual('component-specific',result[0]['outcome']);self.assertEqual(self.repo,result[0]['sources'][0]['repository'])

    def test_no_established_answer_is_preserved_without_inventing_a_rule(self):
        answer=dict(self.answer,outcome='not-established',answer='No policy established in the inspected handler.',sources=[])
        self.assertEqual('not-established',validate_answers(self.root,[answer],['catching-errors'])[0]['outcome'])

    def test_invalid_answer_remains_unaccepted_without_blocking_valid_answers(self):
        invalid=copy.deepcopy(self.answer);invalid.update(id='logging');invalid['sources'][0]['line_end']=999
        results=assess_answers(self.root,[self.answer,invalid],['catching-errors','logging'])
        self.assertTrue(results[0]['source_check_passed']);self.assertFalse(results[1]['source_check_passed'])
        self.assertIn('Invalid source line range',results[1]['validation_error'])
        self.assertEqual([],results[1]['sources']);self.assertEqual(invalid['sources'],results[1]['submitted_sources'])

    def test_inconsistency_needs_two_distinct_source_positions(self):
        answer=dict(self.answer,outcome='inconsistent',sources=[self.source,self.source])
        with self.assertRaisesRegex(ValueError,'both positions'):validate_answers(self.root,[answer],['catching-errors'])

    def test_missing_questions_and_invented_or_changed_evidence_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'exactly one'):validate_answers(self.root,[self.answer],['logging','catching-errors'])
        answer=copy.deepcopy(self.answer);answer['sources'][0]['excerpt']='invented code'
        with self.assertRaisesRegex(ValueError,'excerpt absent'):validate_answers(self.root,[answer],['catching-errors'])
        (self.root/'raw/handler.py').write_text('changed')
        with self.assertRaisesRegex(ValueError,'capture mismatch'):validate_answers(self.root,[self.answer],['catching-errors'])

    def test_search_scope_must_match_the_captured_baseline(self):
        answer=copy.deepcopy(self.answer);answer['search_scope'][0]['commit']='b'*40
        with self.assertRaisesRegex(ValueError,'exact captured baseline'):validate_answers(self.root,[answer],['catching-errors'])

    def test_code_links_are_bound_to_pinned_source_not_supplied_active_urls(self):
        answer=copy.deepcopy(self.answer);answer['sources'][0]['uri']='javascript:alert(1)'
        result=validate_answers(self.root,[answer],['catching-errors'])
        self.assertTrue(result[0]['sources'][0]['uri'].startswith(self.repo+'/blob/'+self.commit))

    def test_preparation_is_resumable_and_preserves_existing_catalogue_and_graph(self):
        from onboarding import jobs
        before=(self.root/'outputs/practices.json').read_bytes();write(self.root/'graph/candidate.json',{'original':'unchanged'})
        with patch.object(jobs,'job_root',return_value=(self.root,{'id':'job','name':'Test','boundary':'fixture'})):
            first=prepare(self.root,'job');second=prepare(self.root,'job')
        self.assertEqual(first,second);self.assertEqual(3,len(first['tasks']))
        self.assertEqual(before,(self.root/'outputs/practices.json').read_bytes());self.assertEqual({'original':'unchanged'},read(self.root/'graph/candidate.json'))
        assigned=[i for t in first['tasks'] for i in read(t['inputs'][0])['assigned_questions']]
        self.assertEqual(set(QUESTIONS),set(assigned));self.assertEqual(9,len(assigned))

    def test_tampered_published_practice_guide_is_rejected(self):
        from onboarding import jobs
        target=self.root/'outputs/practice-studies/study/report.html';target.parent.mkdir(parents=True);target.write_text('original')
        write(self.root/'outputs/practice-study-current.json',dict(directory='outputs/practice-studies/study',artifact_sha256={'report.html':digest(target.read_bytes())}))
        target.write_text('tampered')
        with patch.object(jobs,'job_root',return_value=(self.root,{})):
            with self.assertRaisesRegex(ValueError,'artifact changed'):report_path(self.root,'job')

    def test_agent_guidance_keeps_unknowns_separate_from_actionable_practices(self):
        directory=self.root/'outputs/practice-studies/study'
        good=dict(self.answer,usable_guidance=True);gap=dict(self.answer,id='logging',outcome='not-established',usable_guidance=False)
        write(directory/'answers.json',{'scope':'Bounded evidence only','answers':[good,gap]})
        write(self.root/'outputs/practice-study-current.json',dict(study_id='study',directory='outputs/practice-studies/study',artifact_sha256={'answers.json':digest((directory/'answers.json').read_bytes())}))
        result=published_guidance(self.root)
        self.assertEqual(['catching-errors'],[a['id'] for a in result['usable_guidance']]);self.assertEqual(['logging'],[a['id'] for a in result['knowledge_gaps']])
        self.assertFalse(result['coverage_complete']);self.assertEqual([],published_guidance(self.root,'unrelated')['usable_guidance'])

    def test_source_followup_only_clamps_an_end_range_with_identical_content_hash(self):
        from onboarding import jobs
        answer=copy.deepcopy(self.answer);answer['sources'][0].update(line_end=999,excerpt_sha256=digest((self.root/'raw/handler.py').read_bytes()))
        with patch.object(jobs,'job_root',return_value=(self.root,{'id':'job','name':'Test','boundary':'fixture'})):
            plan=prepare(self.root,'job')
            for task in plan['tasks']:
                ids=read(task['inputs'][0])['assigned_questions']
                write(task['output'],{'answers':[dict(copy.deepcopy(answer),id=i) for i in ids]})
            directory=self.root/'outputs/practice-studies/original'
            write(directory/'answers.json',{'answers':[dict(answer,usable_guidance=False,validation_error='Invalid source line range')]})
            write(self.root/'outputs/practice-study-current.json',{'study_id':'original','directory':'outputs/practice-studies/original'})
            tasks=source_followup_tasks(self.root,'job');packet=read(tasks[0]['inputs'][0]);fixed=packet['replacements'][0]
            self.assertEqual(2,fixed['sources'][0]['line_end']);self.assertEqual(answer['answer'],fixed['answer'])
            self.assertTrue(packet['bindings'][0]['content_hash_unchanged'])
            for task in plan['tasks']:
                value=read(task['output'])
                for a in value['answers']:a['sources'][0]['excerpt_sha256']='0'*64
                write(task['output'],value)
            self.assertEqual([],source_followup_tasks(self.root,'job'))
