"""How recall scores a match (night-run queue item 5). The kind weights, the bonus for being found both ways, the
separate bases and scales of the two legs and the lift for a place's notable things were taken out after not one line
of either test set came back differently without them (tools/recall_ablation.py). What is left: a match scores from 0
to 1 by words or by meaning, whichever is higher; the meaning floor and the spread cut still keep weak matches out; a
place's notable things fill the room after every match."""
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_memory import RecordCase  # noqa: E402

from kotor_player2 import recall  # noqa: E402
from kotor_player2.recall import search, unit  # noqa: E402

MODEL = 'test-embed'


def leaning(cosine):
    """A unit vector at this cosine to (1, 0)."""
    return [cosine, math.sqrt(max(0.0, 1 - cosine * cosine))]


class HowAMatchIsScored(RecordCase):
    def test_the_kind_of_memory_does_not_lift_a_match(self):
        older = self.record.append('summary', 'The droid HK spoke of meatbags.', how='concluded', played=100)
        newer = self.record.append('said_self', 'The droid HK spoke of meatbags!', how='said', played=200)
        found = search(self.record, dict(terms=['droid']), 300, limit=1)
        self.assertEqual([e['id'] for e in found['entries']], [newer])     # equal matches: the later one, whatever its kind
        self.assertNotIn(older, [e['id'] for e in found['entries']])

    def test_a_place_s_notable_things_come_after_every_match(self):
        self.record.append('arrival', 'Arrived at Taris - upper city.', how='saw', played=50, module='tar_m02aa')
        self.record.append('fight', 'A fight with three Vulkars.', how='lived', played=60, module='tar_m02aa')
        strong = self.record.append('said_player', 'The bounty on Bendak is ours.', how='heard', played=100, module='tar_m02aa')
        weak = self.record.append('said_player', 'Someone mentioned a bounty, I think.', how='heard', played=110,
                                  module='tar_m02aa')
        scores = {strong: 1.0, weak: 0.2}
        real = self.record.search_words
        self.record.search_words = lambda terms, **named: [(e, scores[e['id']]) for e, _ in real(terms, **named)]
        found = search(self.record, dict(terms=['bounty'], planet='Taris'), 300, limit=2)
        self.assertEqual({e['id'] for e in found['entries']}, {strong, weak})   # a weak match still ahead of the fill
        self.assertEqual(found['scope'], 'Taris')

    def test_the_meaning_floor_keeps_a_weak_match_out(self):
        weak = self.record.append('noted', 'Kaela likes the rain.', how='concluded', played=100)
        self.record.store_vectors(MODEL, 2, {weak: unit(leaning(recall.MEANING_FLOOR - 0.1)).tobytes()})
        found = search(self.record, dict(queries=['anything']), 300, embed=lambda texts: [[1.0, 0.0]] * len(texts),
                       model=MODEL)
        self.assertEqual(found['entries'], [])

    def test_the_spread_cut_keeps_only_what_is_close_to_the_best(self):
        best = self.record.append('noted', 'Kaela fears the Sith.', how='concluded', played=100)
        close = self.record.append('noted', 'Kaela hates the Sith.', how='concluded', played=110)
        far = self.record.append('noted', 'Kaela once met a Sith.', how='concluded', played=120)
        self.record.store_vectors(MODEL, 2, {best: unit(leaning(0.9)).tobytes(),
                                             close: unit(leaning(0.9 - recall.MEANING_SPREAD / 2)).tobytes(),
                                             far: unit(leaning(0.9 - recall.MEANING_SPREAD * 2)).tobytes()})
        found = search(self.record, dict(queries=['what she fears']), 300, embed=lambda texts: [[1.0, 0.0]] * len(texts),
                       model=MODEL)
        self.assertEqual([e['id'] for e in found['entries']], [best, close])

    def test_the_removed_weights_are_gone(self):
        for name in ('KIND_WEIGHT', 'BOTH_BONUS', 'WORDS_BASE', 'MEANING_BASE', 'SCOPE_SCORE'):
            self.assertFalse(hasattr(recall, name), name)


if __name__ == '__main__':
    unittest.main()
