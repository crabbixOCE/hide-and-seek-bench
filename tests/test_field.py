import unittest
from experiments.field.hiders import choose, pool
from experiments.terra_sol.duel import hide_options
from test_game import network
from transit_seek.game import Game


class FieldTests(unittest.TestCase):
    def test_offer_permutation(self):
        net=network()
        g=Game(net,0)
        def offer(seed):
            return [row['stop'] for row in hide_options(net,g.positions,g.candidates,seed)]
        self.assertEqual(set(offer(9)),g.candidates)
        self.assertEqual(offer(9),offer(9))
        self.assertGreater(len({tuple(offer(i)) for i in range(12)}),1)

    def test_deep_pool(self):
        rows=[dict(stop=str(i),seconds_from_0=i,seconds_from_1=None) for i in range(8)]
        rows.append(dict(stop='unreachable',seconds_from_0=None,seconds_from_1=None))
        self.assertEqual(set(pool(rows,'deep')),{'6','7'})
        self.assertEqual(len(pool(rows,'uniform')),9)
        self.assertEqual({choose(pool(rows,'deep'),i) for i in range(20)},{'6','7'})
