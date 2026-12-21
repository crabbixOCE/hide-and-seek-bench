"""Public deterministic controls. Keep evaluation seeds private during play."""
import random
import json
from experiments.terra_sol.duel import GRAPH, hide_options
from transit_seek.game import Game, Network


def pool(rows, mode):
    if mode == 'uniform':
        return sorted(row['stop'] for row in rows)
    if mode != 'deep':
        raise ValueError(mode)
    ranked = []
    for row in rows:
        times = [row[k] for k in ('seconds_from_0', 'seconds_from_1') if row[k] is not None]
        if times:
            ranked.append((min(times), row['stop']))
    if not ranked:
        raise ValueError('No reachable hiding stops')
    return [sid for _, sid in sorted(ranked, reverse=True)[:(len(ranked)+3)//4]]


def choose(options, seed):
    return random.Random(seed).choice(options)


if __name__ == '__main__':
    net = Network(json.loads(GRAPH.read_text()))
    game = Game(net, 0)
    rows = hide_options(net, game.positions, game.candidates)
    orders = [hide_options(net, game.positions, game.candidates, i) for i in range(12)]
    assert all({r['stop'] for r in order} == game.candidates for order in orders)
    print('Distinct first rows in 12 offers', len({o[0]['stop'] for o in orders}))
    for mode in ('uniform', 'deep'):
        options = pool(rows, mode)
        print(mode, len(options), 'eligible, unique stops in 100 draws',len({choose(options, i) for i in range(100)}))
