"""Filter enriched activity, inspect patches, or retain a cited interpretation."""
import argparse
import json
from pathlib import Path
from onboarding.solution_client import SolutionClient


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir',required=True);parser.add_argument('--job-id',required=True)
    parser.add_argument('--change-type',default='');parser.add_argument('--since',default='');parser.add_argument('--until',default='')
    parser.add_argument('--limit',type=int,default=10);parser.add_argument('--offset',type=int,default=0)
    parser.add_argument('--change-id');parser.add_argument('--file-offset',type=int,default=0)
    parser.add_argument('--assessment',type=Path,help='Explicit JSON input for assess_change; requires exact patch citations and evidence hash')
    args=parser.parse_args();client=SolutionClient(args.data_dir,args.job_id)
    if args.assessment:
        result=client.assess_change(**json.loads(args.assessment.read_text()))
    elif args.change_id:
        result=client.query('change_details',change_id=args.change_id,file_offset=args.file_offset)
    else:
        result=client.query('history_timeline',change_type=args.change_type,since=args.since,until=args.until,limit=args.limit,offset=args.offset)
    print(json.dumps(result,indent=2,ensure_ascii=False))


if __name__=='__main__':main()
