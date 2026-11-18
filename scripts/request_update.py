"""Trigger an opted-in native scheduled update through the app's scoped connection."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from onboarding.solution_client import SolutionClient


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--job-id',required=True);parser.add_argument('--data-dir',required=True);parser.add_argument('--gateway-url',required=True)
    args=parser.parse_args()
    result=SolutionClient(args.data_dir,args.job_id,args.gateway_url)._gateway('scheduled_update')
    print(json.dumps({k:result.get(k) for k in ('phase','active','candidate_job_id')}))
