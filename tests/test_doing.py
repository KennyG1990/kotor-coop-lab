"""When the companion tries a skill on something, what the game says and shows is what it is told happened."""
import copy
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_build import Bridge, Mind  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402

from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

DOOR = dict(id=77, name='Metal Door', tag='door01', type='door', pos=[2, 0, 0], locked=True, open=False)


class Port:
    """Stands in for a game's control port: fixed answers by command, commands kept."""
    def __init__(self, answers, replies=None):
        self.answers, self.replies, self.commands = answers, replies or {}, []

    def state(self, command='netstatus'):
        if command.split()[0] not in self.answers:
            raise RuntimeError('Game refused ' + command.split()[0] + ': unknown command')
        return copy.deepcopy(self.answers[command.split()[0]])

    def cmd(self, command):
        self.commands.append(command)
        return dict(ok=True, output=self.replies.get(command.split()[0], []))


def bridge_at_a_door(temp, verdict):
    bridge = object.__new__(GameBridge)
    bridge.profile = ProfileStore(Path(temp) / 'profile.json')
    bridge.host = Port(dict(
        dumpstate=dict(screen='in_game', leader=2, nearby=[dict(DOOR)], party=[dict(id=2, name='Host', tag='player', pos=[0, 0, 0])]),
        companionstate=dict(playedSeconds=120, module='end_m01aa')))
    bridge.guest = Port(dict(netstatus=dict(module='end_m01aa', sheet=dict(levelUp=False)),
                             coopdump=dict(controlled=340, objects=[dict(id=340, name='Dessa', pos=[1, 0, 0], hp=9, maxhp=9)]),
                             coopresult=verdict),
                        replies=dict(coopskill=['coop use_skill seq=5 actor=340 target=77']))
    return bridge


class TheHostsAnswerToAnAttempt(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()

    def tearDown(self):
        self.temp.cleanup()

    def test_a_door_is_seen_with_whether_it_is_locked(self):
        nearby = bridge_at_a_door(self.temp.name, dict(pending=True)).observe()['nearby']
        self.assertEqual((nearby[0]['locked'], nearby[0]['open']), (True, False))

    def test_a_refusal_is_reported_in_the_games_own_words(self):
        bridge = bridge_at_a_door(self.temp.name, dict(seq=5, accepted=False, reason='target_too_far'))
        said = bridge.intent(dict(kind='use_skill', target_id=77, skill='security'))
        self.assertEqual(bridge.guest.commands, ['coopskill security 77'])
        self.assertEqual(said, 'The game refused the use skill: target too far.')
        self.assertEqual(bridge.last_attempt['refused'], 'target too far')

    def test_no_body_of_theirs_at_that_moment_is_away_not_a_refusal(self):
        # Seen in a hidden game, 2026-11-15: "Can't open it, no slot", and the footlocker was never opened.
        bridge = bridge_at_a_door(self.temp.name, dict(seq=5, accepted=False, reason='no_slot'))
        with self.assertRaises(ValueError) as raised:
            bridge.intent(dict(kind='use_skill', target_id=77, skill='security'))
        self.assertTrue(str(raised.exception).startswith(__import__('kotor_player2.controller').controller.AWAY_REFUSALS))
        self.assertIsNone(getattr(bridge, 'last_attempt', None))

    def test_an_accepted_attempt_is_watched_and_nothing_is_claimed_yet(self):
        bridge = bridge_at_a_door(self.temp.name, dict(seq=5, accepted=True, reason='none'))
        said = bridge.intent(dict(kind='use_skill', target_id=77, skill='security'))
        self.assertIn('what comes of it is still to be seen', said)
        attempt = bridge.last_attempt
        self.assertEqual((attempt['skill'], attempt['name'], attempt['locked']), ('security', 'Metal Door', True))
        self.assertNotIn('refused', attempt)

    def test_a_host_that_does_not_answer_in_time_leaves_it_as_before(self):
        bridge = bridge_at_a_door(self.temp.name, dict(pending=True))
        bridge._verdict = lambda reply, seconds=3: GameBridge._verdict(bridge, reply, seconds=0.2)
        said = bridge.intent(dict(kind='use_skill', target_id=77, skill='security'))
        self.assertIn('completion has not been asserted', said)
        self.assertEqual(bridge.last_attempt['id'], 77)   # still watched: the door may yet open


class DoorBridge(Bridge):
    """The build tests' companion, standing at a door it has just tried."""
    def __init__(self):
        super().__init__()
        self.waiting, self.gear_tick = [], None
        self.door = dict(DOOR)
        self.last_attempt = None

    def observe(self):
        return dict(super().observe(), nearby=[dict(self.door)])


def attempt(**changes):
    return dict(dict(kind='use_skill', skill='security', id=77, name='Metal Door', locked=True, open=False,
                     since=time.monotonic()), **changes)


class WhatTheyAreToldHappened(unittest.TestCase):
    def setUp(self):
        Mind.calls = []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.bridge = DoorBridge()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Mind)
        self.controller._set(mode='player2')

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.health_executor, self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    run_for = __import__('test_build').TheirBuildInTheRunningCompanion.run_for

    def remembered(self):
        return [e['text'] for e in self.controller._memory().select(kinds=('noted',), newest_first=False)]

    def told(self):
        return [c[1] for c in Mind.calls if c[0] == 'decide' and c[1].startswith('[What happened')]

    def test_a_lock_that_gives_way_is_told_as_it_was(self):
        self.bridge.last_attempt = attempt()
        self.bridge.door['locked'] = False
        self.run_for()
        self.assertIn('Dessa tried Security on Metal Door. It worked: it is unlocked now.', self.remembered())
        self.assertEqual(len(self.told()), 1)
        self.assertIn('You tried Security on Metal Door. It worked: it is unlocked now.', self.told()[0])
        self.assertIsNone(self.bridge.last_attempt)
        self.run_for(2)
        self.assertEqual(len(self.told()), 1)   # told once

    def test_a_refusal_is_told_with_the_games_reason(self):
        self.bridge.last_attempt = attempt(refused='target too far')
        self.run_for()
        self.assertIn('Dessa tried Security on Metal Door. It could not be done: it was out of your reach.', self.remembered())
        self.assertIn('It could not be done: it was out of your reach.', self.told()[0])

    def test_until_something_shows_nothing_is_said(self):
        self.bridge.last_attempt = attempt()
        self.run_for()
        self.assertEqual((self.remembered(), self.told()), ([], []))
        self.assertIsNotNone(self.bridge.last_attempt)

    def test_a_lock_that_holds_is_told_as_a_failure(self):
        self.bridge.last_attempt = attempt(since=time.monotonic() - 13)
        self.run_for()
        self.assertIn('Dessa tried Security on Metal Door. It did not work: it is still locked.', self.remembered())
        self.assertIn('It did not work: it is still locked.', self.told()[0])

    def test_a_thing_they_used_that_opens_is_told(self):
        self.bridge.last_attempt = attempt(kind='interact', skill=None, locked=False, name='Footlocker')
        self.bridge.door.update(locked=False, open=True)
        self.run_for()
        self.assertIn('Dessa tried to use Footlocker. It is open now.', self.remembered())

    def test_what_the_player_said_is_answered_first(self):
        self.bridge.last_attempt = attempt()
        self.bridge.door['locked'] = False
        self.controller.unanswered.append('Are you through yet?')
        self.run_for(3)
        order = [c[1][:14] for c in Mind.calls if c[0] == 'decide']
        self.assertEqual(order, ['Are you throug', '[What happened'])

    def test_a_scripted_companion_records_it_and_is_not_asked_to_speak(self):
        self.controller._set(mode='scripted')
        self.bridge.last_attempt = attempt()
        self.bridge.door['locked'] = False
        self.run_for(2)
        self.assertIn('Dessa tried Security on Metal Door. It worked: it is unlocked now.', self.remembered())
        self.assertEqual(Mind.calls, [])


if __name__ == '__main__':
    unittest.main()
