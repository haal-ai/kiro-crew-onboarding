import tempfile
import unittest
from pathlib import Path
from onboarding.risk_subjects import summarize,subject
from onboarding.common import write


class RiskSubjects(unittest.TestCase):
    def test_deduplicates_commits_across_small_paths_before_calculating_share(self):
        with tempfile.TemporaryDirectory() as temp:
            areas=[dict(repository='repo',area='regression/V1',evidence={'a':['repo/commit/1','repo/commit/2'],'b':['repo/commit/3']}),dict(repository='repo',area='regression/V2',evidence={'a':['repo/commit/1'],'b':['repo/commit/3']})]
            row=summarize(Path(temp),dict(areas=areas))['subjects'][0]
            self.assertEqual(row['subject'],'Testing and validation')
            self.assertEqual(row['authors'],{'a':2,'b':1})
            self.assertEqual(row['unique_commits'],3)
            self.assertAlmostEqual(row['dominant_share'],2/3)
            self.assertFalse(row['limited_activity'])

    def test_uses_reviewed_responsibility_or_explicit_repository_fallback(self):
        self.assertEqual(subject('service/engine','repo',{'repo':'Reservation processing'}),'Reservation processing')
        self.assertEqual(subject('service/engine','repo',{}),'Application work · repo')
        self.assertEqual(subject('.github/copilot-instructions.md','repo',{}),'AI guidance and tooling')
        self.assertEqual(subject('.github/workflows','repo',{}),'Build and deployment')

    def test_unrelated_solutions_languages_and_people_use_their_own_evidence(self):
        cases=[('billing','src/invoice.py','Python billing service','alex@example.test'),('warehouse','internal/stock.go','Inventory synchronization','Casey'),('web','client/cart.tsx','Shopping interface','dev-17'),('mobile','Sources/Checkout.swift','Mobile checkout','sam@example.test'),('payments','src/Payment.cs','Payment processing','Jules'),('queue','src/worker.rs','Queue processing','Team identity')]
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);facts=[];areas=[]
            for slug,path,purpose,person in cases:
                repo='https://github.com/unrelated-team/'+slug
                facts.append(dict(kind='purpose',repository=repo,title=purpose,usable=True))
                evidence={person:[repo+'/commit/'+str(i) for i in range(4)],'another-author':[repo+'/commit/4']}
                areas.extend([dict(repository=repo,area=path,evidence=evidence),dict(repository=repo,area='lib/helper',evidence=evidence)])
            facts.append(dict(kind='purpose',repository='https://github.com/unrelated-team/billing',title='Unsupported guess',usable=False))
            write(root/'outputs/architecture-guide-current.json',{'directory':'outputs/guide'})
            write(root/'outputs/guide/guide.json',{'facts':facts})
            rows=summarize(root,dict(areas=areas))['subjects']
            self.assertEqual(len(rows),len(cases))
            by_title={r['subject']:r for r in rows}
            for _,_,purpose,person in cases:
                row=by_title[purpose]
                self.assertEqual(row['dominant_author'],person)
                self.assertEqual(row['unique_commits'],5)
                self.assertEqual(row['dominant_share'],.8)

    def test_unknown_structure_is_not_presented_as_a_guessed_subject(self):
        self.assertEqual(subject('specs/business-rules','repo',{}),'Application work · repo')
        self.assertEqual(subject('.kiro-custom/source','repo',{}),'Application work · repo')
        self.assertEqual(subject('.github/skills-library','repo',{}),'Build and deployment')
