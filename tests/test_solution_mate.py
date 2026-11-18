import importlib.util
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location('prepare_solution_mate',
    Path(__file__).resolve().parents[1] / 'scripts/prepare_solution_mate.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class SolutionMateTests(unittest.TestCase):
    def profile(self):
        return {'mcpServers': {'other-solution': {'command': 'bash', 'args': ['/app/launcher.sh'],
            'env': {'ONBOARDING_JOB_ID': 'job_other', 'ONBOARDING_DATA_DIR': '/data',
                    'ONBOARDING_SOLUTION_NAME': 'Other solution'}}}}

    def build(self, profile=None, solution='Other solution'):
        return module.prepare(profile or self.profile(), solution, 'other-workspace',
                              '/project', 'coordinator-template', '/app', '/skills/mate/SKILL.md')

    def test_generic_binding_and_read_only_approvals(self):
        profile = self.profile()
        bundle = self.build(profile)
        self.assertEqual(bundle['create']['workspace'], 'other-workspace')
        self.assertEqual(bundle['binding']['job_id'], 'job_other')
        operations = bundle['capabilities']['operations']
        prompt = next(o['value'] for o in operations if o['section'] == 'prompt')
        self.assertIn('/project/mate-work', prompt)
        self.assertIn('job_other', prompt)
        self.assertNotIn('INTERNAL_PROJECT', prompt)
        self.assertFalse(any(o['section'] == 'allowedTools' and o['id'].endswith('/analyze_need') for o in operations))
        self.assertEqual(profile, self.profile())
        transport = next(o['value'] for o in operations if o['section'] == 'mcpServers')
        self.assertEqual(transport['env'], {})
        self.assertIn('--job-id', transport['args'])
        self.assertIn('job_other', transport['args'])

    def test_refuses_mislabelled_solution(self):
        with self.assertRaises(ValueError):
            self.build(solution='Different solution')

    def test_refuses_multi_solution_profile(self):
        profile = self.profile()
        profile['mcpServers']['second'] = profile['mcpServers']['other-solution']
        with self.assertRaises(ValueError):
            self.build(profile)
