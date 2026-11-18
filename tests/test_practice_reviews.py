import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding.common import capture
from onboarding import practice_reviews, practices


class ReviewDecisionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.repo='https://github.com/example/service'
        self.base='a'*40;self.merge='b'*40;self.current='c'*40
        self.value=dict(repository=self.repo,baseline_commit=self.current,number=7,
            pr={'merged_at':'2026-01-01','merge_commit_sha':self.merge},merge_first_parent=self.base,
            completeness={'comments':True,'reviews':True,'discussion':True},
            comments=[{'id':11,'body':'Keep state separate because names can collide.','html_url':'https://github.com/example/service/pull/7#discussion_r11','path':'state.cpp'}],
            historical_files=[{'role':'before','path':'state.cpp','commit':self.base,'text':'flags[key] = value;'},
                              {'role':'merged','path':'state.cpp','commit':self.merge,'text':'flags[type][key] = value;'}])
        self.baselines={self.repo:{'commit':self.current}}

    def entry(self):
        ref=capture(self.root,json.dumps(self.value),{'kind':'test'})
        return dict(repository=self.repo,practice_kind='review-decision',rule='Separate state by type',
            rationale='Names may collide',failure_prevented='Cross-type overwrite',exceptions='Only shared state',
            current_assessment='Current code retains the separation',currency='follow-when-touching',
            canonical_example={'repository':self.repo,'path':'state.cpp'},sources=[],review_status='llm-reviewed',
            review_evidence=dict(snapshot=ref,comment_id=11,quote='because names can collide',uri=self.value['comments'][0]['html_url'],outcome='adopted',
                before={'path':'state.cpp','commit':self.base,'excerpt':'flags[key] = value;'},
                after={'path':'state.cpp','commit':self.merge,'excerpt':'flags[type][key] = value;'}))

    def test_changed_code_and_reason_can_establish_local_decision_without_three_recurrences(self):
        self.assertTrue(practices.establishment(self.entry(),self.root,self.baselines))

    def test_merging_alone_and_withdrawn_advice_do_not_establish_a_rule(self):
        self.value['pr']['merge_commit_sha']=None
        self.assertFalse(practices.establishment(self.entry(),self.root,self.baselines))
        self.value['pr']['merge_commit_sha']=self.merge
        entry=self.entry();entry['review_evidence']['outcome']='withdrawn'
        self.assertFalse(practices.establishment(entry,self.root,self.baselines))

    def test_forged_quote_or_unmodified_code_is_rejected(self):
        entry=self.entry();entry['review_evidence']['quote']='invented policy'
        with self.assertRaisesRegex(ValueError,'quote'):practices.establishment(entry,self.root,self.baselines)
        self.value['historical_files'][0]['text']+=' flags[type][key] = value;'
        with self.assertRaisesRegex(ValueError,'changed code'):practices.establishment(self.entry(),self.root,self.baselines)

    def test_current_baseline_and_exact_snapshot_are_bound(self):
        entry=self.entry()
        with self.assertRaisesRegex(ValueError,'baseline'):practices.establishment(entry,self.root,{self.repo:{'commit':'d'*40}})
        path=self.root/entry['review_evidence']['snapshot']['local_path'];path.chmod(0o644);path.write_text('{}')
        with self.assertRaisesRegex(ValueError,'snapshot changed'):practices.establishment(entry,self.root,self.baselines)

    def test_review_quotes_are_verified_as_sources_without_claiming_adoption(self):
        from onboarding.common import write
        from onboarding.evidence import verify_source
        entry=self.entry();ref=entry['review_evidence']['snapshot'];write(self.root/'outputs/practice-review-capture.json',{'snapshots':[ref]})
        self.baselines[self.repo]['source_id']='source_1'
        source=dict(source_id='source_1',version=ref['sha256'],uri=self.value['comments'][0]['html_url'],excerpt='because names can collide')
        self.assertEqual('captured-pr-comment',verify_source(source,self.root,[],self.baselines)['evidence_kind'])
        source['excerpt']='invented reviewer policy'
        with self.assertRaisesRegex(ValueError,'excerpt absent'):verify_source(source,self.root,[],self.baselines)

    def test_unrelated_current_code_cannot_prove_the_review_decision(self):
        entry=self.entry();entry['canonical_example']['path']='unrelated.cpp'
        with self.assertRaisesRegex(ValueError,'Current example'):practices.establishment(entry,self.root,self.baselines)

    def test_incomplete_history_and_global_enforcement_are_not_accepted(self):
        self.value['completeness']['comments']=False
        self.assertFalse(practices.establishment(self.entry(),self.root,self.baselines))
        self.value['completeness']['comments']=True;entry=self.entry();entry['currency']='enforce'
        with self.assertRaisesRegex(ValueError,'repository-wide'):practices.establishment(entry,self.root,self.baselines)

    def test_existing_convention_still_requires_three_examples(self):
        entry=self.entry();entry['practice_kind']='recurring-convention'
        entry['sources']=[dict(repository=self.repo,commit=self.current,path='x',line_start=1,line_end=2)]
        self.assertFalse(practices.establishment(entry,self.root,self.baselines))

    def test_capture_refuses_unregistered_or_unbounded_prs_before_network(self):
        with patch.object(practice_reviews,'api') as api:
            with self.assertRaises(ValueError):practice_reviews.capture_prs(self.root,{},[{'repository':self.repo,'number':7}])
            with self.assertRaises(ValueError):practice_reviews.capture_prs(self.root,{},[{}]*11)
            api.assert_not_called()

    def test_capture_limits_are_explicit_and_thread_replies_retained(self):
        self.value.update(comments=self.value['comments']+[dict(self.value['comments'][0],id=12,in_reply_to_id=11,body='The current API prevents that change.')],gaps=[])
        entry=self.entry();result=practice_reviews.candidates(self.root,{'snapshots':[entry['review_evidence']['snapshot']]})
        self.assertEqual(1,len(result));self.assertEqual(2,len(result[0]['comments']))
        self.assertEqual('candidate-not-established',result[0]['review_status'])

    def test_new_job_retains_explicit_opt_in_and_rejects_out_of_scope_pr(self):
        from onboarding import jobs
        config={'name':'Fixture','boundary':'Explicit fixture scope','sources':[{'type':'git','location':self.repo}],
                'practice_review_prs':[{'repository':self.repo,'number':7}]}
        job=jobs.create(self.root/'jobs-data',config)
        self.assertEqual(config['practice_review_prs'],job['config']['practice_review_prs'])
        config['practice_review_prs'][0]['repository']='https://github.com/other/repo'
        with self.assertRaisesRegex(ValueError,'registered Git'):jobs.create(self.root/'other-data',config)
