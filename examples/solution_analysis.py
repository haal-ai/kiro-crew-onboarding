"""Start or poll the same independently reviewed analysis used by the app."""
import argparse
import json
from onboarding.solution_client import SolutionClient


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir',required=True);parser.add_argument('--job-id',required=True)
    parser.add_argument('--gateway-url',default='http://localhost:5476')
    parser.add_argument('--text');parser.add_argument('--kind',choices=['text','jira','upload'],default='text')
    parser.add_argument('--fictitious',action='store_true');parser.add_argument('--request-id')
    args=parser.parse_args();client=SolutionClient(args.data_dir,args.job_id,args.gateway_url)
    if args.request_id:result=client.analysis_status(args.request_id)
    elif args.text:result=client.analyze_need(args.text,kind=args.kind,fictitious=args.fictitious)
    else:parser.error('Supply --text to start work or --request-id to poll it')
    print(json.dumps(result,indent=2))
    # A completed result carries result.id; reuse it without guessing:
    if result.get('phase')=='completed':print(json.dumps(client.query('need_dossier',investigation_id=result['result']['id']),indent=2))


if __name__=='__main__':main()
