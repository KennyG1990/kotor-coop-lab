"""Companions vary (Ken, 2026-11-22: "Yes, vary them"): more sparks, a rolled place to begin, and the last few
companions written on this PC handed to the model to be unlike."""
import json
from pathlib import Path
import random
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from kotor_player2 import persona  # noqa: E402
from kotor_player2.persona import (ANGLES, PAST_FILE, PAST_KEPT, creation_messages, past_companions, remember_past,  # noqa: E402
                                   resolve_creation, roll_sparks)
from test_character_sheet import sheet  # noqa: E402


class MoreToRoll(unittest.TestCase):
    def test_every_spark_is_from_its_list_and_the_age_is_a_grown_one(self):
        for seed in range(200):
            sparks = roll_sparks('scout', random.Random(seed))
            self.assertIn(sparks['speech'], persona.SPEECH)
            self.assertIn(sparks['humour'], persona.HUMOUR)
            self.assertIn(sparks['tie'], persona.TIES)
            self.assertIn(sparks['habit'], persona.HABITS)
            self.assertTrue(19 <= sparks['age'] <= 66)

    def test_two_rolls_rarely_meet(self):
        # With the longer lists, two companions sharing all of homeworld, background, speech and tie is rare.
        rolls = [roll_sparks('soldier', random.Random(n)) for n in range(300)]
        keys = {(r['homeworld'], r['background'], r['speech'], r['tie']) for r in rolls}
        self.assertGreater(len(keys), 290)

    def test_a_place_to_begin_is_rolled_with_the_choices(self):
        seen = {resolve_creation({}, random.Random(n))['write_from'] for n in range(200)}
        self.assertEqual(seen, set(ANGLES))

    def test_the_lists_hold_no_story_spoilers(self):
        everything = ' '.join(persona.HOMEWORLDS + persona.TEMPERS + persona.FLAWS + persona.DRIVES + persona.SPEECH
                              + persona.HUMOUR + persona.TIES + persona.HABITS + persona.ANGLES
                              + sum(persona.BACKGROUNDS.values(), ())).lower()
        for spoiler in ('revan', 'malak', 'bastila', 'star forge', 'jedi council'):
            self.assertNotIn(spoiler, everything)


class EarlierCompanions(unittest.TestCase):
    def test_each_one_written_is_kept_in_short_and_only_the_last_few(self):
        with tempfile.TemporaryDirectory() as folder:
            for n in range(PAST_KEPT + 3):
                one = sheet(f'Name{n}')
                remember_past(folder, one)
            kept = past_companions(folder)
            self.assertEqual(len(kept), PAST_KEPT)
            self.assertEqual(kept[-1]['name'], f'Name{PAST_KEPT + 2}')
            self.assertEqual(set(kept[-1]), {'name', 'homeworld', 'occupation', 'voice'})

    def test_nothing_kept_or_unreadable_is_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(past_companions(folder), [])
            (Path(folder) / PAST_FILE).write_text('not json', encoding='utf-8')
            self.assertEqual(past_companions(folder), [])
            remember_past(folder, {'identity': {}})              # no name: nothing to keep
            remember_past(folder, sheet('Kira'))                 # and a good one still goes in after a bad file
            self.assertEqual([p['name'] for p in past_companions(folder)], ['Kira'])

    def test_the_request_carries_them_and_the_place_to_begin(self):
        seed = resolve_creation(dict(gender='female', class_name='scout'), random.Random(4))
        seed['avoid'] = [dict(name='Quivik', homeworld='refugee convoy', occupation='trapper', voice='Clipped.')]
        system, user = creation_messages(seed)
        request = json.loads(user['content'])
        self.assertEqual(request['earlier_companions'][0]['name'], 'Quivik')
        self.assertEqual(request['write_from'], seed['write_from'])
        self.assertIn('clearly unlike every one of them', system['content'])

    def test_a_first_companion_has_nobody_to_be_unlike(self):
        seed = resolve_creation({}, random.Random(5))
        request = json.loads(creation_messages(seed)[1]['content'])
        self.assertNotIn('earlier_companions', request)


class APromptOfTheirOwn(unittest.TestCase):
    """Ken, 2026-11-22: "each character should have it's own prompt to avoid the model re using ideas inside the same
    prompt"."""

    def test_two_characters_are_written_from_different_prompts(self):
        prompts = {creation_messages(resolve_creation({}, random.Random(n)))[0]['content'] for n in range(30)}
        self.assertEqual(len(prompts), 30)
        frames = {next(b for b in persona.BRIEFS if text.startswith(b)) for text in prompts}
        self.assertGreater(len(frames), 4)

    def test_the_same_character_is_asked_the_same_way_again(self):
        seed = resolve_creation({}, random.Random(7))
        self.assertEqual(creation_messages(seed)[0]['content'], creation_messages(dict(seed))[0]['content'])

    def test_every_prompt_keeps_the_rules_the_sheet_is_checked_by(self):
        for n in range(30):
            text = creation_messages(resolve_creation({}, random.Random(n)))[0]['content']
            for rule in ('Endar Spire', 'Use the given name exactly', 'convictions:', 'secret:', 'opening:',
                         'Return only the JSON object', 'Rules the sheet must keep'):
                self.assertIn(rule, text)
            for spoiler in ('Bastila', 'Star Forge', 'amnesia', 'Carth'):
                self.assertNotIn(spoiler, text)

    def test_earlier_companions_go_in_without_their_sample_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            one = sheet('Kira')
            one['identity']['voice'] = 'Clipped and dry, all hard consonants: "Move, or be moved."'
            remember_past(folder, one)
            self.assertEqual(past_companions(folder)[0]['voice'], 'Clipped and dry, all hard consonants')


if __name__ == '__main__':
    unittest.main()
