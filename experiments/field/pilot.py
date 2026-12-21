"""One policy per city, exhaustively replayed against eight hidden placements."""
import json, random, sys
from pathlib import Path
from experiments.terra_sol.duel import GRAPH, routes, first_hop
from transit_seek.game import Game, Network, Rules
from transit_seek import clues

HERE = Path(__file__).parent
RULES = Rules(time_budget_seconds=7200, max_actions=120)
LETTERS='ABCDEFGH'


def board(net):
    g=Game(net, 0, RULES)
    ds=[routes(net,s,0)[0] for s in g.positions]
    stops=sorted(s for s in g.candidates if min(d.get(s,99999) for d in ds)<3600)
    sample=random.Random(731).sample(stops,8)
    options=[a for a in g.legal_actions() if a['type'].startswith('ask')]
    answers=[[str(clues.answer(net,a,g.positions,g.last_moves,0,s)) for s in sample] for a in options]
    prompt="""Play transit search. No tools. Output ONLY one JSON object {"q":0,"order":"ABCDEFGH"} replacing values with your choice. A stationary hider is equally likely at each of eight stops. Choose one opening question by integer index, then a priority permutation of all eight letters. After its truthful answer, remove incompatible stops, then both seekers pursue the first remaining stop on your list until ruled out or captured, repeating down the list. Seekers alternate steps starting with seeker 1 after seeker 0 asks. A scheduler supplies fastest paths with waiting, passes 60s if unreachable, and removes visited stops. Shared 7200 seconds, 120 actions. Maximize captures then minimize time. Starting travel seconds per stop from seekers [0,1], null unreachable, approximate due to waits and turns. Questions listed as [index,cost seconds,answers A through H].\n"""
    prompt+=json.dumps({k:[d.get(s) for d in ds] for k,s in zip(LETTERS,sample)})+'\n'
    prompt+=json.dumps([[i,clues.cost(a['type'],300),answers[i]] for i,a in enumerate(options)])
    return sample,options,prompt


def evaluate(net, policy):
    sample,opts,_=board(net)
    assert type(policy['q'])==int and 0<=policy['q']<len(opts)
    assert sorted(policy['order'])==list(LETTERS)
    outcomes=[]
    for target in sample:
        g=Game(net,0,RULES,target=target)
        g.candidates=set(sample)
        g.step(opts[policy['q']])
        left=len(g.candidates)
        while not g.done:
            origin=g.positions[g.active_seeker]
            goal=next(sample[LETTERS.index(k)] for k in policy['order'] if sample[LETTERS.index(k)] in g.candidates)
            _,prev=routes(net,origin,g.elapsed)
            dest=first_hop(origin,goal,prev)
            g.step({'type':'move','seeker':g.active_seeker,'to':dest} if dest else {'type':'pass'})
        check=Game(net,0,RULES,target=target)
        check.candidates=set(sample)
        for e in g.events:
            check.step(e['action'],e['hider_action'])
        assert check.result()==g.result()
        outcomes.append([g.reason,g.elapsed,g.actions,left])
    return outcomes


if __name__=='__main__':
    city=sys.argv[1]
    net=Network(json.loads((GRAPH if city=='auckland' else GRAPH.with_name('second_city.json')).read_text()))
    folder=HERE/city
    folder.mkdir(exist_ok=True)
    _,_,prompt=board(net)
    prompt_file=folder/'prompt.txt'
    if prompt_file.exists():
        assert prompt_file.read_text()==prompt+'\n'
    else:
        prompt_file.write_text(prompt+'\n')
    report=dict(graph=net.fingerprint, placements=board(net)[0], models={})
    for path in sorted(folder.glob('*.policy')):
        results=evaluate(net,json.loads(path.read_text()))
        report['models'][path.stem]=results
        print(path.stem,sum(row[0]=='capture' for row in results),'captures')
    if report['models']:
        out=folder/'results.json'
        if out.exists():
            assert json.loads(out.read_text())==report
        else:
            out.write_text(json.dumps(report,indent=2)+'\n')
