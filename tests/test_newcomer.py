import tempfile
import unittest
from pathlib import Path
from onboarding.common import write
from onboarding.decision_ledger import identity
from onboarding.newcomer import load


class NewcomerEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.claims={'c':{'statement':'An outside query enters RI, which sends it to an application.'}}
        self.item={'title':'RI','text':'Receives the outside request in this example.','claim_ids':['c']}
        self.guide={'schema_version':1,'sections':[self.item], 'glossary':[dict(self.item)],'claim_sha256':{'c':identity(self.claims['c'])}}

    def save(self):write(self.root/'outputs/newcomer-guide.json',self.guide)

    def test_unknown_expansion_can_explain_sourced_role(self):
        self.save();self.assertEqual(self.guide,load(self.root,self.claims))

    def test_stale_or_excluded_fact_cannot_support_a_guide(self):
        self.save()
        with self.assertRaisesRegex(ValueError,'excluded fact'):load(self.root,{})
        with self.assertRaisesRegex(ValueError,'fact changed'):load(self.root,{'c':{'statement':'Changed meaning'}})

    def test_invented_acronym_expansion_is_rejected(self):
        self.guide['glossary'][0]['expansion']='Reservation Interface';self.save()
        with self.assertRaisesRegex(ValueError,'expansion'):load(self.root,self.claims)

    def test_guide_is_optional_and_does_not_manufacture_a_summary(self):
        self.assertIsNone(load(self.root,self.claims))
