"""What a reply is told: only the rules that bear on the line, found by meaning (focus.py)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402

from kotor_player2 import focus  # noqa: E402
from kotor_player2.loot import RULE as LOOT_RULE  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

KEYS = sorted(focus.FOR)


def embed_by_rule(chosen):
    """A stand-in for embeddings: every anchor points along its own rule's axis; a line points along the rules it is
    given in `chosen` (a dict of line -> {rule: weight})."""
    anchors = {text: key for key, texts in focus.FOR.items() for text in texts}

    def embed(texts):
        out = []
        for text in texts:
            weights = {anchors[text]: 1.0} if text in anchors else chosen.get(text, {})
            out.append([weights.get(key, 0.0) for key in KEYS] + [0.0 if weights else 1.0])
        return out
    return embed


class FocusTests(unittest.TestCase):
    def setUp(self):
        focus._vectors.clear()

    def test_the_closest_rules_are_chosen_and_the_rest_left_out(self):
        embed = embed_by_rule({'What is in the box?': {'loot': 1.0}})
        self.assertEqual(focus.by_meaning('What is in the box?', embed), {'loot'})

    def test_no_more_than_the_closest_few_and_none_far_behind(self):
        line = 'Search the room and open the box, then pick the lock.'
        embed = embed_by_rule({line: {'loot': 1.0, 'task': 0.95, 'then': 0.9, 'use_skill': 0.85, 'party': 0.3}})
        got = focus.by_meaning(line, embed)
        self.assertLessEqual(len(got), focus.MOST)
        self.assertEqual(got, {'loot', 'task', 'then'})
        embed = embed_by_rule({'Hm.': {'loot': 1.0, 'party': 0.5}})
        self.assertEqual(focus.by_meaning('Hm.', embed), {'loot'})          # party is far behind the closest

    def test_small_talk_brings_no_situational_rule(self):
        embed = embed_by_rule({})                                             # far from every moment
        self.assertEqual(focus.by_meaning('How are you holding up?', embed), set())

    def test_when_meaning_cannot_be_had_everything_is_sent(self):
        def broken(texts):
            raise OSError('no embeddings')
        self.assertIsNone(focus.by_meaning('What is in the box?', broken))
        self.assertIsNone(focus.by_meaning('What is in the box?', None))
        self.assertIsNone(focus.by_meaning('', embed_by_rule({})))
        self.assertIsNone(focus.chosen(None, {}, {}, False))

    def test_the_moments_are_asked_for_once(self):
        calls = []
        base = embed_by_rule({})

        def counting(texts):
            calls.append(len(texts))
            return base(texts)
        focus.by_meaning('one', counting)
        focus.by_meaning('two', counting)
        self.assertEqual(calls, [sum(len(t) for t in focus.FOR.values()), 1, 1])

    def test_the_games_own_facts_add_what_they_must(self):
        self.assertEqual(focus.by_facts(dict(fighting=True), {}, False), {'fighting', 'discipline'})
        self.assertEqual(focus.by_facts({}, {}, True), {'task', 'then', 'nearby'})
        self.assertEqual(focus.by_facts({}, dict(people=['Carth']), False), {'party'})
        self.assertEqual(focus.by_facts({}, dict(ask='effort'), False), {'nearby', 'then', 'self'})
        self.assertEqual(focus.by_facts({}, dict(ask='none', attempt='pressure'), False), {'nearby', 'then', 'self'})
        self.assertEqual(focus.by_facts({}, dict(ask='none', attempt='none'), False), set())

    def test_rules_that_need_the_sheet_bring_it(self):
        self.assertIn('sheet', focus.chosen({'loot'}, {}, {}, False))
        self.assertNotIn('sheet', focus.chosen({'party'}, {}, {}, False))
        self.assertEqual(focus.chosen(set(), {}, {}, False), set())

    def test_the_reply_request_carries_only_the_chosen_rules(self):
        temp = temp_dir()
        self.addCleanup(temp.cleanup)
        profile = ProfileStore(Path(temp.name) / 'profile.json')
        profile.configure({'game_client_id': GAME_ID})
        profile.set_sheet(sheet())
        client = Player2Client(GAME_ID)
        context = dict(connected=True, actions_allowed=True, module='end_m01aa',
                       nearby=[dict(id=7, name='Footlocker', type='placeable', dist=3.0, container=True)])

        def system(extra):
            return client._decision_request(profile.snapshot(), 'line', dict(context, **extra), None, False)[0][0]['content']
        full, chat, loot = system({}), system(dict(_focus=[])), system(dict(_focus=['loot']))
        self.assertIn(LOOT_RULE.strip()[:60], full)
        self.assertNotIn(LOOT_RULE.strip()[:60], chat)
        self.assertIn(LOOT_RULE.strip()[:60], loot)
        for key, snippet in (('duel', '- duel: you fight someone travelling with you'),
                             ('gift', '- gift: you give something you carry'),
                             ('pazaak', '- pazaak: you sit down to a game of pazaak')):
            self.assertIn(snippet, full)
            self.assertNotIn(snippet, chat)
            self.assertIn(snippet, system(dict(_focus=[key])))
        self.assertLess(len(chat), len(loot))
        self.assertLess(len(loot), len(full))


if __name__ == '__main__':
    unittest.main()


class StageDirectionsAreRouted(unittest.TestCase):
    """A note from the world ("[A fight has just ended.]") is routed by its own words, like a line: unrouted, it carried
    every rule (seen 2026-11-23 in the prompt trace, compiler.py: 6 of 10 replies, about 11,500 characters of rules)."""

    def setUp(self):
        import test_plan
        self.plan = test_plan
        self.look = lambda *a: test_plan.InPlay.look(self, *a)
        test_plan.InPlay.setUp(self)

    def tearDown(self):
        self.plan.InPlay.tearDown(self)

    def test_a_stage_direction_is_routed_by_its_words(self):
        seen = []
        note = 'A fight has just ended.'

        class Client(self.plan.Planner):
            def embed(self, texts):
                return embed_by_rule({note: {'fighting': 1.0}})(texts)

            def decide(self, profile, message, context, memory=None, talk=False):
                seen.append((message, context.get('_focus')))
                return self.plan_answer()

            def plan_answer(self):
                return dict(reply='Right.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])

        focus._vectors.clear()
        self.controller._think(Client(GAME_ID), self.profile.snapshot(), '[' + note + ']', {})
        self.assertEqual(seen, [('[' + note + ']', ['fighting'])])
