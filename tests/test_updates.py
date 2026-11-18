import asyncio
import copy
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
import networkx as nx
from onboarding import jobs,updates,history,code_knowledge,knowledge_review
from onboarding.common import read,write,command,digest,capture
from onboarding.solution_client import SolutionClient
from backend import runtime


class Updates(unittest.TestCase):
    def fixture(self,tmp):
        data=Path(tmp)/'data';upstream=Path(tmp)/'upstream';upstream.mkdir()
        command(['git','init','-q'],cwd=upstream)
        command(['git','config','user.email','test@example.invalid'],cwd=upstream);command(['git','config','user.name','Test'],cwd=upstream)
        (upstream/'main.cpp').write_text('send(order);\n');command(['git','add','.'],cwd=upstream)
        self.commit(upstream,'First','2026-10-16T12:00:00Z');sha=command(['git','rev-parse','HEAD'],cwd=upstream).strip()
        repository='https://github.com/example/service'
        job=jobs.create(data,dict(name='Service',boundary='Service code',sources=[dict(type='git',location=repository)]));root=Path(job['workspace'])
        target=root/'repos/source_1';target.parent.mkdir();command(['git','clone','-q',str(upstream),str(target)])
        baseline=dict(repository=repository,commit=sha,local_path='repos/source_1',source_id='source_1',captured_at='2026-10-17T00:00:00Z',complete=True)
        write(root/'evidence/capture.json',dict(records=[],baselines={repository:baseline},gaps=[],coverage=[baseline],captured_at='2026-10-17T00:00:00Z'))
        window=dict(since='2025-10-17T00:00:00Z',until='2026-10-17T00:00:00Z',depth_months=12,risk_since='2026-04-17T00:00:00Z',risk_months=6,baselines={repository:sha})
        need=dict(id='need:example/service#1',repository=repository,title='First handler',body='',uri=repository+'/pull/1',merged_at='2026-10-16T14:00:00Z',commits=[sha],phase=None,branch='first',gaps=[],requirements=[],ticket_candidates=[])
        detail=dict(sha=sha,complete=True,files=[{'filename':'main.cpp'}],raw_evidence=[])
        fragment=dict(repository=repository,baseline=baseline,window=window,needs=[need],commits=[dict(sha=sha,date='2026-10-16T12:00:00Z',author={'name':'Test'},message='First')],details={sha:detail},excluded_commits=[],excluded_prs=[],bot_patterns=[],complete=True,selected_prs=1,merged_prs=1)
        write(root/'history/fragments/example__service.json',fragment);write(root/'history/details/example__service'/(sha+'.json'),detail)
        history.assemble(root,job,window,[fragment],[],{'state':'not-configured'})
        write(root/'history/window.json',window);write(root/'outputs/glossary.json',dict(entries=[dict(term='S',meaning='Service',source={'source_id':'doc'})]))
        return data,job,root,upstream,repository,sha

    def commit(self,repo,message,date):
        subprocess.run(['git','commit','-qm',message],cwd=repo,env=dict(os.environ,GIT_AUTHOR_DATE=date,GIT_COMMITTER_DATE=date),check=True)

    def redirect_clone(self,upstream):
        def run(args,**kwargs):
            args=list(args)
            if args[:2]==['git','clone']:args[-2]=str(upstream)
            return command(args,**kwargs)
        return run

    def prepare(self,data,job):
        with patch('onboarding.updates.now',return_value='2026-10-18T07:00:00+00:00'):return updates.prepare(data,job['id'])

    def test_real_git_capture_is_staged_resumable_and_preserves_previous_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            data,job,root,repo,url,old=self.fixture(tmp);before=(root/'history/need-change.json').read_bytes()
            (repo/'extra.cpp').write_text('receive(order);\n');command(['git','add','.'],cwd=repo);self.commit(repo,'Second','2026-10-18T06:00:00Z')
            child=self.prepare(data,job);self.assertEqual(self.prepare(data,job)['id'],child['id'])
            with patch('onboarding.updates.command',side_effect=self.redirect_clone(repo)),patch('onboarding.updates.now',return_value='2026-10-18T07:00:00+00:00'):
                result=updates.capture(data,child['id'])
            self.assertEqual(result['changed_repositories'],[url]);candidate=Path(child['workspace'])
            self.assertNotEqual(read(candidate/'evidence/capture.json')['baselines'][url]['commit'],old)
            self.assertEqual((root/'history/need-change.json').read_bytes(),before)
            self.assertEqual(jobs.knowledge_root(data,job['id'])[0],root)
            with patch('onboarding.updates.command') as fetch:self.assertEqual(updates.capture(data,child['id']),result);fetch.assert_not_called()

    def test_workspace_settings_validate_persist_inherit_and_lock_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            data,job,root,repo,url,old=self.fixture(tmp)
            before=(root/'history/need-change.json').read_bytes()
            self.assertEqual(updates.settings(data,job['id'])['history_months'],12)
            for invalid in (0,121,True,2.5,'12'):
                with self.assertRaisesRegex(ValueError,'History depth'):updates.settings(data,job['id'],dict(history_months=invalid,code_dfd=False))
            with self.assertRaisesRegex(ValueError,'boolean'):updates.settings(data,job['id'],dict(history_months=24,code_dfd='yes'))
            saved=updates.settings(data,job['id'],dict(history_months=24,code_dfd=True))
            self.assertTrue(saved['pending_history_change']);self.assertEqual(saved['analyzed_history_months'],12)
            child=self.prepare(data,job)
            self.assertEqual(child['config']['history_months'],24);self.assertTrue(child['config']['code_dfd'])
            with self.assertRaisesRegex(ValueError,'current update'):updates.settings(data,job['id'],dict(history_months=6,code_dfd=False))
            updates.record(data,job['id'],phase='blocked')
            with self.assertRaisesRegex(ValueError,'current update'):updates.settings(data,job['id'],dict(history_months=6,code_dfd=False))
            self.assertEqual((root/'history/need-change.json').read_bytes(),before)

    def test_changed_history_period_rescans_actual_graph_for_expansion_and_shrink(self):
        for months,expected in ((24,2),(1,1)):
            with self.subTest(months=months),tempfile.TemporaryDirectory() as tmp:
                data,job,root,repo,url,old=self.fixture(tmp)
                updates.settings(data,job['id'],dict(history_months=months,code_dfd=False))
                child=self.prepare(data,job);candidate=Path(child['workspace'])
                with patch('onboarding.updates.command',side_effect=self.redirect_clone(repo)),patch('onboarding.updates.now',return_value='2026-10-18T07:00:00+00:00'):updates.capture(data,child['id'])
                prs=[dict(number=i,title=title,body='',html_url=url+'/pull/'+str(i),merged_at=merged,head={'ref':'work'},user={'type':'User','login':'author'}) for i,title,merged in ((1,'Recent handler','2026-10-16T14:00:00Z'),(2,'Older handler','2025-03-16T14:00:00Z'))]
                member=dict(sha=old,commit=dict(author={'name':'Test'},committer={'date':'2026-10-16T12:00:00Z'},message='First'))
                class API:
                    def __init__(self,root):self.calls=0
                    def get(self,endpoint):return {'commits':1}
                    def pages(self,endpoint):return [member]
                scans=[]
                def listing(api,repository,since,until):
                    scans.append(since)
                    return [p for p in prs if history.date(since)<=history.date(p['merged_at'])]
                with patch('onboarding.history.GitHub',API),patch('onboarding.history.Jira',return_value=Mock(audit={'state':'not-configured'})),patch('onboarding.history.list_pulls',side_effect=listing):result=history.build(data,child['id'])
                self.assertEqual(result['needs'],expected);self.assertEqual(scans,[read(candidate/'history/window.json')['since']])
                graph,_=history.load(candidate)
                titles={d['title'] for _,d in graph.nodes(data=True) if d['kind']=='need'}
                self.assertEqual('Older handler' in titles,months==24)
                updates.publish(data,child['id'])
                self.assertFalse(updates.settings(data,job['id'])['pending_history_change'])
                # Preferences belong to the workspace even after a snapshot publishes.
                updates.settings(data,job['id'],dict(history_months=6,code_dfd=False))
                self.assertEqual(self.prepare(data,job)['config']['history_months'],6)

    def test_dfd_settings_hide_access_without_deleting_saved_evidence(self):
        from onboarding.dfd_access import status
        with tempfile.TemporaryDirectory() as tmp:
            data,job,root,repo,url,old=self.fixture(tmp)
            pointer=root/'outputs/architecture-current.json'
            write(pointer,dict(directory='outputs/architecture/saved',reconciliation={'reviewed':True}))
            write(root/'outputs/architecture/saved/architecture.json',dict(nodes=[],edges=[],graph={}))
            write(root/'control/code-dfd-option.json',dict(enabled=True))
            original=pointer.read_bytes()
            updates.settings(data,job['id'],dict(history_months=12,code_dfd=False))
            self.assertFalse(SolutionClient(data,job['id']).code_dfd()['dfd']['available'])
            updates.settings(data,job['id'],dict(history_months=12,code_dfd=True))
            self.assertTrue(status(*jobs.knowledge_root(data,job['id']))['available'])
            self.assertEqual(pointer.read_bytes(),original)

    def test_saved_practices_need_pointer_and_active_snapshot_recovery_survive_publication(self):
        from onboarding.cli import dispatch
        from onboarding.recovery import pending
        with tempfile.TemporaryDirectory() as tmp:
            data,job,root,repo,url,old=self.fixture(tmp)
            identifier='a'*20;directory='outputs/practices/'+identifier
            write(root/directory/'practices.json',dict(established=[]))
            write(root/'outputs/practices-current.json',dict(id=identifier,directory=directory))
            write(root/'outputs/need-current.json',dict(id=identifier))
            child=self.prepare(data,job);candidate=Path(child['workspace'])
            with patch('onboarding.updates.command',side_effect=self.redirect_clone(repo)):updates.capture(data,child['id'])
            self.assertEqual(read(candidate/'outputs/need-current.json')['id'],identifier)
            write(candidate/'outputs/history-coverage.json',read(root/'outputs/history-coverage.json'))
            updates.publish(data,child['id'])
            state=dispatch('v2_status',dict(data_dir=str(data),job_id=job['id'],channel='practices'))
            self.assertEqual(state['phase'],'completed');self.assertTrue(state['result']['not_refreshed_by_history_update'])
            write(candidate/'control/v2-practices-status.json',dict(phase='extracting',id=identifier))
            recovery=pending(data)
            self.assertEqual(len(recovery),1);self.assertEqual(recovery[0]['job_id'],job['id']);self.assertEqual(recovery[0]['code'],['practices'])

    def test_empty_repository_remains_verified_empty_on_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            data,job,root,repo,url,old=self.fixture(tmp)
            empty=Path(tmp)/'empty';empty.mkdir();command(['git','init','-q'],cwd=empty)
            cap=read(root/'evidence/capture.json');cap['baselines']={};cap['coverage']=[dict(repository=url,source_id='source_1',complete=True,empty_repository=True)]
            write(root/'evidence/capture.json',cap)
            child=self.prepare(data,job)
            with patch('onboarding.updates.command',side_effect=self.redirect_clone(empty)):
                result=updates.capture(data,child['id'])
            self.assertEqual(result['changed_repositories'],[])
            captured=read(Path(child['workspace'])/'evidence/capture.json')
            self.assertEqual(captured['baselines'],{});self.assertTrue(captured['coverage'][0]['empty_repository'])

    def test_incremental_history_fetches_only_delta_and_keeps_prior_needs(self):
        with tempfile.TemporaryDirectory() as tmp:
            data,job,root,repo,url,old=self.fixture(tmp)
            (repo/'extra.cpp').write_text('receive(order);\n');command(['git','add','.'],cwd=repo);self.commit(repo,'Second','2026-10-18T06:00:00Z');new=command(['git','rev-parse','HEAD'],cwd=repo).strip()
            child=self.prepare(data,job);candidate=Path(child['workspace'])
            with patch('onboarding.updates.command',side_effect=self.redirect_clone(repo)),patch('onboarding.updates.now',return_value='2026-10-18T07:00:00+00:00'):updates.capture(data,child['id'])
            pr=dict(number=2,title='Second handler',body='',html_url=url+'/pull/2',merged_at='2026-10-18T06:01:00Z',head={'ref':'second'},user={'type':'User','login':'author'})
            member=dict(sha=new,commit=dict(author={'name':'Test'},committer={'date':'2026-10-18T06:00:00Z'},message='Second'))
            class API:
                def __init__(self,root):self.root=root;self.calls=0;self.refs={}
                def get(self,endpoint):
                    value={'commits':1} if '/pulls/' in endpoint else dict(sha=new,files=[{'filename':'extra.cpp'}],commit=member['commit'])
                    self.refs[endpoint]=capture(self.root,json.dumps({'endpoint':endpoint,'data':value}),{'source_type':'github-history'});self.calls+=1;return value
                def evidence(self,endpoint):return self.refs[endpoint]
                def pages(self,endpoint):return [member]
            jira=Mock(audit={'state':'not-configured'})
            with patch('onboarding.history.GitHub',API),patch('onboarding.history.Jira',return_value=jira),patch('onboarding.history.list_pulls',return_value=[pr]) as listing:
                result=history.build(data,child['id'])
            self.assertEqual(listing.call_args.args[2],'2026-10-17T00:00:00Z')
            self.assertEqual(result['needs'],2);self.assertTrue(result['coverage_complete'])
            graph,_=history.load(candidate);self.assertEqual({d['title'] for _,d in graph.nodes(data=True) if d['kind']=='need'},{'First handler','Second handler'})

    def test_publication_preserves_binding_human_reviews_and_old_graph(self):
        with tempfile.TemporaryDirectory() as tmp:
            data,job,root,repo,url,old=self.fixture(tmp);client=SolutionClient(data,job['id']);before=(root/'history/need-change.json').read_bytes()
            entry=knowledge_review.catalog(data,job['id'],'glossary')['entries'][0]
            knowledge_review.save(data,job['id'],'glossary',entry['id'],'edit',entry['base_sha256'],0,changes={'meaning':'Human explanation'},actor='user')
            child=self.prepare(data,job);candidate=Path(child['workspace'])
            with patch('onboarding.updates.command',side_effect=self.redirect_clone(repo)),patch('onboarding.updates.now',return_value='2026-10-18T07:00:00+00:00'):updates.capture(data,child['id'])
            old_report=read(root/'outputs/history-coverage.json');write(candidate/'outputs/history-coverage.json',dict(old_report,window=dict(old_report['window'],until='2026-10-18T07:00:00Z')))
            write(candidate/'history/need-change.json',read(root/'history/need-change.json'))
            updates.publish(data,child['id'])
            self.assertEqual(client.root,candidate);self.assertEqual(client.binding_root,root)
            self.assertEqual(client.query('documentation_glossary')['result']['entries'][0]['meaning'],'Human explanation')
            self.assertEqual((root/'history/need-change.json').read_bytes(),before)
            self.assertEqual(updates.status(data,job['id'])['current_snapshot_job_id'],child['id'])
            self.assertEqual(updates.publish(data,child['id'])['phase'],'completed')
            self.assertEqual(knowledge_review.journal(candidate)['revision'],1)

    def test_failed_update_cannot_advance_cutoff_or_replace_published_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            data,job,root,repo,url,old=self.fixture(tmp);child=self.prepare(data,job)
            write(Path(child['workspace'])/'outputs/history-coverage.json',dict(coverage_complete=False))
            with self.assertRaisesRegex(ValueError,'incomplete'):updates.publish(data,child['id'])
            self.assertEqual(jobs.knowledge_root(data,job['id'])[0],root)
            self.assertEqual(updates.status(data,job['id'])['last_successful_until'],'2026-10-17T00:00:00Z')

    def test_snapshot_pointer_cannot_cross_solution_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            data,job,root,repo,url,old=self.fixture(tmp)
            other=jobs.create(data,dict(name='Other',boundary='Other',sources=[dict(type='git',location=url)]))
            write(root/'control/knowledge-current.json',{'job_id':other['id']})
            with self.assertRaisesRegex(ValueError,'different solution'):jobs.knowledge_root(data,job['id'])

    def test_unchanged_reviewed_dfd_is_reused_without_reanalysis(self):
        with tempfile.TemporaryDirectory() as tmp:
            data,job,root,repo,url,old=self.fixture(tmp)
            job['config']['code_dfd']=True;jobs.save(data,job)
            write(root/'outputs/architecture-current.json',dict(id='a'*20,directory='outputs/architecture/retained',reconciliation={'reviewed':True},gaps=[]))
            write(root/'outputs/architecture/retained/architecture.json',dict(nodes=[],edges=[],graph={'baselines':read(root/'evidence/capture.json')['baselines']}))
            child=self.prepare(data,job)
            with patch('onboarding.updates.command',side_effect=self.redirect_clone(repo)):result=updates.capture(data,child['id'])
            self.assertTrue(result['dfd_reused']);self.assertFalse(result['changed_repositories'])
            self.assertTrue((Path(child['workspace'])/'outputs/architecture-current.json').exists())

    def test_only_verified_unchanged_repository_reviews_are_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            data,job,root,repo,url,old=self.fixture(tmp)
            write(root/'outputs/architecture-current.json',dict(id='a'*20))
            packet=root/'packet.json';write(packet,dict(repository=url,baseline={'commit':old}))
            author=dict(name='author',inputs=[str(packet)]);check=dict(name='check',output=str(root/'check.json'))
            write(root/'check.json',dict(passed=True,findings=[]))
            write(root/'control/code-knowledge'/('a'*20)/'plan.json',dict(tasks=[author]))
            write(root/'control/tasks'/('code_check_'+digest(b'author')[:20]+'.json'),check)
            child=dict(update={'parent_workspace':str(root)})
            with patch('onboarding.review.attest_review_transport',side_effect=[dict(spawn_id='a'),dict(spawn_id='b')]):self.assertIsNotNone(code_knowledge.retained_repository(data,child,url,{'commit':old}))
            with patch('onboarding.review.attest_review_transport') as verify:self.assertIsNone(code_knowledge.retained_repository(data,child,url,{'commit':'f'*40}));verify.assert_not_called()
            with patch('onboarding.review.attest_review_transport',side_effect=ValueError('tampered')):self.assertIsNone(code_knowledge.retained_repository(data,child,url,{'commit':old}))


class UpdateRuntime(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_requests_reuse_one_update_and_publish_after_history(self):
        gate=asyncio.Event();calls=[]
        async def call(ctx,op,args=None,**kw):
            calls.append(op)
            if op=='update_prepare':return dict(id='candidate',config={'code_dfd':False})
            if op=='update_capture':await gate.wait();return dict(changed_repositories=[],dfd_reused=False,until='end')
            if op=='history_build':return dict(coverage_complete=True)
            if op=='update_status':return {'phase':'preparing'}
            return {}
        with patch.object(runtime,'call',side_effect=call),patch.object(runtime,'UPDATE_ACTIVE',{}),patch.object(runtime,'ACTIVE',{}),patch.object(runtime,'NEED_ACTIVE',{}),patch.object(runtime,'CODE_ACTIVE',{}),patch.object(runtime,'PRACTICE_ACTIVE',{}):
            await runtime.start_update(None,'owner');await runtime.start_update(None,'owner')
            self.assertEqual(calls.count('update_prepare'),1)
            running=runtime.UPDATE_ACTIVE['owner'];gate.set();await running
            self.assertLess(calls.index('history_build'),calls.index('update_publish'))

    async def test_disabled_schedule_never_creates_an_update(self):
        async def call(ctx,op,args=None,**kw):
            self.assertEqual(op,'update_schedule');return {'enabled':False}
        with patch.object(runtime,'call',side_effect=call),patch.object(runtime,'UPDATE_ACTIVE',{}):
            self.assertEqual((await runtime.start_update(None,'owner',scheduled=True))['phase'],'disabled')


if __name__=='__main__':unittest.main()
