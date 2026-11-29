import json
import tempfile
import unittest
from pathlib import Path
from onboarding import jobs

EXAMPLE = Path(__file__).resolve().parents[1] / 'config/job.presentation-forge.example.json'


class PresentationForgeExample(unittest.TestCase):
    def test_example_creates_a_workspace(self):
        with tempfile.TemporaryDirectory() as temp:
            job = jobs.create(temp, json.loads(EXAMPLE.read_text()))
            self.assertTrue(Path(job['workspace']).is_dir())

    def test_example_targets_the_public_repository(self):
        config = json.loads(EXAMPLE.read_text())
        self.assertEqual([{'type': 'git', 'location': 'https://github.com/haal-ai/kiro-crew-presentation-forge'}], config['sources'])


if __name__ == '__main__':
    unittest.main()
