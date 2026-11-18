"""Custom read-only graph traversal beyond the bounded MCP neighborhood tools."""
import argparse
from collections import Counter
from onboarding.solution_client import SolutionClient


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir',required=True);parser.add_argument('--job-id',required=True)
    parser.add_argument('--code-dfd',action='store_true',help='Traverse the enabled published code DFD instead of activity history')
    args=parser.parse_args();client=SolutionClient(args.data_dir,args.job_id)
    if args.code_dfd:
        state=client.query('code_architecture',view='dfd-status')['dfd']
        print('Code DFD:',state)
        if not state['available']:return
        graph,signature=client.code_dfd_graph()
        print('Snapshot:',signature,'Nodes:',len(graph),'Data exchanges:',graph.number_of_edges())
        for source,target,flow in graph.edges(data=True):print(graph.nodes[source].get('label',source),'→',flow.get('label',''),'→',graph.nodes[target].get('label',target))
        return
    graph,signature=client.history_graph()
    print('Solution:',client.name,'Snapshot:',signature)
    # Example: combine every selected change's evidence into a custom file ranking.
    counts=Counter()
    for identity,node in graph.nodes(data=True):
        if node.get('kind')=='need':
            for target in graph.successors(identity):
                if graph.nodes[target].get('kind')=='file':counts[(graph.nodes[target]['repository'],graph.nodes[target]['path'])]+=1
    for (repo,path),count in counts.most_common(20):print(count,repo,path)
    print('Counts are captured need/file associations, not causal impact or test success.')


if __name__=='__main__':main()
