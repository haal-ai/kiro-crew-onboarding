"""Filter full saved practices locally and join them to repositories in the graph."""
import argparse
from collections import Counter
from onboarding.solution_client import SolutionClient


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir',required=True);parser.add_argument('--job-id',required=True)
    parser.add_argument('--text',default='');parser.add_argument('--language',default='')
    args=parser.parse_args();client=SolutionClient(args.data_dir,args.job_id)
    saved=client.query('practices',language=args.language)
    rows=[e for e in saved['result']['established'] if args.text.casefold() in ' '.join(str(e.get(k,'')) for k in ('rule','applicability','rationale','language','category')).casefold()]
    graph,history_hash=client.history_graph();needs=Counter(n['repository'] for _,n in graph.nodes(data=True) if n.get('kind')=='need')
    print('Practice snapshot:',saved['snapshot_sha256'],'History snapshot:',history_hash)
    for entry in rows:
        print(entry['repository'],needs[entry['repository']],'captured changes',entry['id'],entry['rule'])
        print('Applies:',entry.get('applicability'),'Limits:',entry.get('limitations'))
        example=entry.get('canonical_example') or {};print('Example:',example.get('uri'))
    print('Historical associations do not prove that a particular change followed a practice.')


if __name__=='__main__':main()
