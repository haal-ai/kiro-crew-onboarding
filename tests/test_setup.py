"""Changed-path mechanical checks; clean native-copy proof is separate."""
import asyncio
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from backend import runtime

spec = importlib.util.spec_from_file_location('setup_runtime', Path(__file__).resolve().parents[1]/'scripts/setup_runtime.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ('requirements.txt', 'package.json', 'package-lock.json'):
            (self.root/name).write_text('fixture')
        for key, value in dict(ROOT=self.root, PYTHON=self.root/'.venv/bin/python',
                               STAMP=self.root/'.venv/onboarding-runtime.json').items():
            p = patch.object(setup, key, value); p.start(); self.addCleanup(p.stop)

    def test_partial_runtime_is_not_ready(self):
        setup.PYTHON.parent.mkdir(parents=True)
        setup.PYTHON.touch(mode=0o700)
        self.assertFalse(setup.ready())

    def test_provision_is_local_and_bounded(self):
        def run(argv, **kwargs):
            self.assertGreater(kwargs['timeout'], 0)
            self.assertEqual('true', kwargs['env']['PIP_REQUIRE_VIRTUALENV'])
            if 'venv' in argv:
                setup.PYTHON.parent.mkdir(parents=True)
                setup.PYTHON.touch(mode=0o700)
            if argv[0] == 'npm':
                path=self.root/'node_modules/@viz-js/viz/package.json'
                path.parent.mkdir(parents=True);path.write_text('{}')
            return subprocess.CompletedProcess(argv, 0)
        with patch.object(setup.subprocess, 'run', side_effect=run) as process:
            setup.provision()
            self.assertTrue(setup.ready())
            count=process.call_count
            setup.provision()
            self.assertEqual(count, process.call_count)
            pip=process.call_args_list[1].args[0]
            self.assertEqual(str(setup.PYTHON),pip[0])
            (self.root/'requirements.txt').write_text('changed')
            self.assertFalse(setup.ready())

    def test_failed_install_has_cooldown_and_explicit_retry(self):
        with patch.object(setup.subprocess, 'run', side_effect=OSError('private-index-secret')) as process:
            with self.assertRaisesRegex(RuntimeError,'App-local dependency setup failed') as error:
                setup.provision()
            self.assertNotIn('private-index-secret',str(error.exception))
            with self.assertRaisesRegex(RuntimeError,'failed recently'):
                setup.provision()
            self.assertEqual(1,process.call_count)
            with self.assertRaises(RuntimeError): setup.provision(force=True)
            self.assertEqual(2,process.call_count)

    def test_setup_failure_is_actionable(self):
        with patch.object(runtime.subprocess,'run',return_value=subprocess.CompletedProcess([],1)):
            with self.assertRaisesRegex(runtime.RuntimeSetupError,'scripts/install.sh'):
                runtime.call_sync(self.root,'list')

    def test_setup_work_leaves_event_loop_responsive(self):
        import time
        async def check():
            ticks=0
            async def heartbeat():
                nonlocal ticks
                for _ in range(10): ticks+=1;await asyncio.sleep(.005)
            with patch.object(runtime,'call_sync',side_effect=lambda *a: time.sleep(.08)):
                from types import SimpleNamespace
                await asyncio.gather(runtime.call(SimpleNamespace(data_dir=self.root),'list'),heartbeat())
            self.assertEqual(10,ticks)
        asyncio.run(check())


if __name__ == '__main__': unittest.main()
