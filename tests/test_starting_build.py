"""A hidden companion's first level: its skills and first feat are chosen, by it or from its priorities,
and sent with the engine's quick creation, which alone gives a new character no skill at all."""
import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_build import Bridge, Mind, options  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402

from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import CLASS_SLOTS, create_guest, starting_choice  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402


def start_options():
    """What the engine reports a new scoundrel may choose (the shape coopguestoptions prints)."""
    return options(level=1, points=8, recommended='c2|a-1|s2:4,3:4|f113|p')


class Game:
    """Stands in for the hidden guest's control port."""
    def __init__(self, creation=None, refuse_choice=False):
        self.creation, self.refuse_choice, self.commands = creation, refuse_choice, []

    def cmd(self, command):
        self.commands.append(command)
        if command.startswith('coopnewguest') and len(command.split()) == 4 and self.refuse_choice:
            raise RuntimeError('Game refused coopnewguest: Command failed: more skill points than a new character has')
        return dict(ok=True, output=[])   # no creation screen controls: a hidden game

    def state(self, command='netstatus'):
        self.commands.append(command)
        if command.startswith('coopguestoptions') and self.creation:
            return self.creation
        raise RuntimeError('Game refused ' + command.split()[0] + ': unknown command')


def profile(priorities=('persuade', 'computeruse')):
    return dict(name='Dessa', build=dict(class_name='scoundrel', gender='female', skill_priority=list(priorities)))


SLOT = CLASS_SLOTS[('scoundrel', 'female')]


class TheirFirstLevel(unittest.TestCase):
    def test_without_a_mind_their_priorities_are_followed_as_far_as_the_rules_allow(self):
        choice, summary, why = starting_choice(Game(start_options()), SLOT, profile()['build'])
        # Persuade is a class skill: four ranks for four points. Computer Use is not: two ranks for four.
        self.assertEqual(choice, 'c2|a-1|s0:2,4:4|f113|p')
        self.assertEqual(summary['skills'], {'Computer Use': 2, 'Persuade': 4})
        self.assertEqual(summary['feats'], ['Dueling'])   # the game's recommended feat fills the place
        self.assertEqual(why, '')

    def test_their_own_choice_is_used_and_kept_inside_the_rules(self):
        asked = []
        def choose(opts):
            asked.append(opts['level'])
            return dict(ability=3, skills=[dict(id=2, ranks=9), dict(id=6, ranks=1)], feats=[84, 9], powers=[20],
                        why='I learned to go unseen long before I learned to shoot.')
        choice, summary, why = starting_choice(Game(start_options()), SLOT, profile()['build'], choose)
        self.assertEqual(asked, [1])
        # Stealth to its cap of four, one rank of Security; the three points left go the game's way. One feat, no ability, no power.
        self.assertTrue(choice.startswith('c2|a-1|s'))
        self.assertEqual(summary['skills']['Stealth'], 4)
        self.assertEqual(summary['skills']['Security'], 1)
        self.assertEqual(sum(summary['skills'].values()), 8)
        self.assertEqual(summary['feats'], ['Toughness'])
        self.assertIn('go unseen', why)

    def test_a_mind_that_fails_never_stops_a_character_being_made(self):
        def choose(opts):
            raise RuntimeError('Player2 app is not reachable.')
        choice, summary, why = starting_choice(Game(start_options()), SLOT, profile()['build'], choose)
        self.assertEqual((choice, why), ('c2|a-1|s0:2,4:4|f113|p', ''))

    def test_an_engine_that_cannot_say_what_may_be_chosen_gives_nothing(self):
        self.assertIsNone(starting_choice(Game(None), SLOT, profile()['build']))


class MakingTheHiddenCharacter(unittest.TestCase):
    def test_the_choice_is_sent_with_the_quick_creation(self):
        game = Game(start_options())
        actual = create_guest(game, profile())
        self.assertEqual(game.commands[-1], f'coopnewguest {SLOT} Dessa c2|a-1|s0:2,4:4|f113|p')
        self.assertEqual(actual['skills'], {'Computer Use': 2, 'Persuade': 4})
        self.assertEqual(actual['starting'], 'Level 1: Dueling; Computer Use +2, Persuade +4.')
        self.assertTrue(actual['skill_priorities_applied'])

    def test_their_own_choice_is_marked_as_theirs(self):
        game = Game(start_options())
        actual = create_guest(game, profile(), lambda opts: dict(skills=[dict(id=2, ranks=4)], feats=[84], why='Habit.'))
        self.assertEqual(actual['starting_why'], 'Habit.')
        self.assertFalse(actual['skill_priorities_applied'])
        self.assertIn('Toughness', actual['starting'])

    def test_if_the_engine_refuses_the_choice_they_are_made_the_plain_way(self):
        game = Game(start_options(), refuse_choice=True)
        actual = create_guest(game, profile())
        self.assertEqual(game.commands[-1], f'coopnewguest {SLOT} Dessa')
        self.assertIsNone(actual['skills'])

    def test_on_the_upstream_engine_nothing_changes(self):
        game = Game(None)
        actual = create_guest(game, profile())
        self.assertEqual([c for c in game.commands if c.startswith('coopnewguest')], [f'coopnewguest {SLOT} Dessa'])
        self.assertEqual(actual['source'], 'pinned engine quick creation; engine-recommended skills')


class Line:
    def __init__(self, answer):
        self.answer = answer

    def open(self, request, timeout):
        self.payload = json.loads(request.data)
        return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(self.answer)))])).encode())


class AskingWhoTheyAlreadyWere(unittest.TestCase):
    def setUp(self):
        self.who = dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[],
                        build=dict(class_name='scoundrel', gender='female', skill_priority=[]), actual_build=None)

    def test_the_question_is_about_their_past_and_not_about_growing(self):
        line = Line(dict(ability=None, skills=[], feats=[84], powers=[], why='It was the work.'))
        Player2Client(GAME_ID, opener=line).choose_level(self.who, start_options(), start=True)
        system, user = (m['content'] for m in line.payload['messages'][:2])
        self.assertIn('Before any of this began you were already someone', system)
        self.assertNotIn('You have come through enough', system)
        self.assertIn('about how you came by what you can do', system)
        self.assertIn('You are a new Scoundrel: this is what you start with.', user)
        self.assertIn('SKILLS: 8 point(s)', user)

    def test_a_later_level_is_asked_as_before(self):
        line = Line(dict(ability=None, skills=[], feats=[84], powers=[], why='Because.'))
        Player2Client(GAME_ID, opener=line).choose_level(self.who, options())
        system, user = (m['content'] for m in line.payload['messages'][:2])
        self.assertIn('You have come through enough', system)
        self.assertIn('You are becoming level 2 (Scoundrel).', user)


class StartMind(Mind):
    seen = []

    def choose_level(self, profile, opts, recent=(), asked=(), own=None, gear=None, start=False):
        StartMind.seen.append((opts['level'], start))
        return dict(ability=None, skills=[dict(id=2, ranks=4)], feats=[84], powers=[], why='I was a thief first.')


class JoinBridge(Bridge):
    """A companion that is not in the game yet; joining makes its body, as the real bridge does."""
    def __init__(self, store):
        super().__init__()
        self.waiting, self.store, self.joined = [], store, 0
        self.guest_after, self.guest = self.guest, None

    def join(self):
        self.joined += 1
        if not self.store.snapshot()['actual_build']:
            actual = create_guest(Game(start_options()), self.store.snapshot(), getattr(self, 'start_chooser', None))
            actual.update(name='Dessa', level=1)
            self.store.record_actual(actual)
        self.guest = self.guest_after
        return 'Companion connected. Existing saves were preserved.'


class WhoChoosesTheFirstLevel(unittest.TestCase):
    def setUp(self):
        StartMind.seen, Mind.calls = [], []
        Mind.gear_answer = dict(changes=[], why='')
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.bridge = JoinBridge(self.profile)
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=StartMind)

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.health_executor, self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def remembered(self):
        return [e['text'] for e in self.controller._memory().select(kinds=('level',), newest_first=False)]

    def test_with_player2_they_say_who_they_already_were(self):
        self.controller._set(mode='player2')
        self.controller._handle('connect', None)
        self.assertEqual(StartMind.seen, [(1, True)])
        actual = self.profile.snapshot()['actual_build']
        self.assertEqual(actual['skills']['Stealth'], 4)
        self.assertIn('They start with: Toughness', self.controller.snapshot()['last_action'])
        self.assertTrue(any('came into this journey already able' in t and 'I was a thief first.' in t for t in self.remembered()))

    def test_scripted_they_are_made_from_their_priorities_and_player2_is_not_asked(self):
        self.controller._set(mode='scripted')
        self.controller._handle('connect', None)
        self.assertEqual(StartMind.seen, [])
        self.assertTrue(self.profile.snapshot()['actual_build']['skill_priorities_applied'])
        self.assertTrue(any('came into this journey already able' in t for t in self.remembered()))

    def test_when_the_player_decides_level_ups_player2_is_not_asked(self):
        self.profile.configure({'level_ups': 'player'})
        self.controller._set(mode='player2')
        self.controller._handle('connect', None)
        self.assertEqual(StartMind.seen, [])

    def test_a_body_that_already_exists_is_not_made_or_noted_again(self):
        self.controller._set(mode='player2')
        self.controller._handle('connect', None)
        self.bridge.guest = None
        self.controller._handle('connect', None)
        self.assertEqual(len(StartMind.seen), 1)
        self.assertEqual(len([t for t in self.remembered() if 'came into this journey' in t]), 1)


if __name__ == '__main__':
    unittest.main()
