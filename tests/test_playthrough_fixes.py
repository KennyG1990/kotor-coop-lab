"""Unit and controller integration tests for Wave 8 playtest bug fixes and campaign harness guards."""
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import Line as Wire, reply  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_doing import Port  # noqa: E402
from test_plan import ListBridge, Planner, use  # noqa: E402

from kotor_player2 import focus, goal, interject, persona, reader  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import STUCK_SECONDS, GameBridge  # noqa: E402
from kotor_player2.player2 import Player2Client, repeated_line  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.record import Record  # noqa: E402
from kotor_player2.witness import Witness  # noqa: E402


class InterjectAndWitnessCleanliness(unittest.TestCase):
    def test_placeables_doors_brackets_and_tutorials_never_trigger_interject(self):
        base = dict(
            module='end_m01ab',
            screen='conversation',
            party=[dict(id=2, name='Lisper', tag='player')],
            nearby=[
                dict(id=501, name='Escape Pod', tag='end_pod', type='placeable'),
                dict(id=502, name='Door', tag='end_door01', type='door'),
                dict(id=503, name='Trask', tag='end_trask', type='creature'),
            ],
        )
        # Escape pod placeable popup
        pod = dict(base, conversation=dict(
            kind='dialog', dialog='end_pod', entry=0, speakerId=501, speaker='Escape Pod', owner=501,
            text='[This is the last escape pod and your only hope of survival.]',
        ))
        self.assertIsNone(interject.extract_npc_line(pod, dict(player='Lisper'), own_name='Kellar'))

        # Door popup even without brackets
        door = dict(base, conversation=dict(
            kind='dialog', dialog='end_door', entry=1, speakerId=502, speaker='Door', owner=502,
            text='Security lockdown remains active on this bulkhead until override codes are entered.',
        ))
        self.assertIsNone(interject.extract_npc_line(door, dict(player='Lisper'), own_name='Kellar'))

        # Tutorial UI instructions spoken by Trask
        tut = dict(base, conversation=dict(
            kind='dialog', dialog='end_trask01', entry=5, speakerId=503, speaker='Trask', owner=503,
            text='Left-click my portrait now to switch me to the party leader, then use me to open the door.',
        ))
        self.assertIsNone(interject.extract_npc_line(tut, dict(player='Lisper'), own_name='Kellar'))

        # Real in-world NPC line still works (including lowercase .dlg speaker tag resolved via place['dialog'])
        real = dict(base, conversation=dict(
            kind='dialog', dialog='end_carth01', entry=9, speakerId=999, speaker='carth', owner=999,
            text='This is Carth Onasi on your personal communicator. Get to the escape pods immediately!',
        ))
        got = interject.extract_npc_line(
            real,
            dict(player='Lisper', dialog=dict(count=1, lines=['Carth: This is Carth Onasi on your personal communicator. Get to the escape pods immediately!'])),
            own_name='Kellar',
        )
        self.assertIsNotNone(got)
        self.assertEqual(got[2], 'Carth')
        # Remote communicator call is detected so prompt forbids physical-presence hallucinations ("His eyes are on you")
        self.assertTrue(interject.is_remote_comm('Carth', got[3], real))
        sys_msg = interject.interject_messages('WHO', partner='Lisper', area='Starboard', speaker='Carth', npc_words=got[3], remote=True)[0]['content']
        self.assertIn('NOT physically in the room', sys_msg)

    def test_witness_skips_stunt_untitled_computer_menus_and_pure_ui_brackets_but_keeps_skill_tags(self):
        tmp = temp_dir()
        self.addCleanup(tmp.cleanup)
        rec = Record(Path(tmp.name) / 'record.sqlite')
        self.addCleanup(rec.close)
        wit = Witness(rec, 'Kellar')

        # 1. Cutscene stunt module (`stunt_00` / `Untitled`) produces zero arrival clutter
        wit.see(
            dict(module='stunt_00', area='Untitled', party=[dict(id=2, name='Lisper')], nearby=[]),
            dict(playedSeconds=100, module='stunt_00', areaName='Untitled', player='Lisper'),
        )
        self.assertEqual(rec.select(kinds=('arrival',)), [])

        # 2. Real module arrival + Carth comm + UI popups + computer terminal commands + [Lie] tag
        wit.heard = 10
        wit.see(
            dict(
                module='end_m01ab',
                area='Endar Spire - Starboard Section',
                party=[dict(id=2, name='Lisper')],
                nearby=[
                    dict(id=90, name='Door', type='door'),
                    dict(id=91, name='Escape Pod', type='placeable'),
                ],
            ),
            dict(
                playedSeconds=120,
                module='end_m01ab',
                areaName='Endar Spire - Starboard Section',
                player='Lisper',
                dialog=dict(
                    count=20,
                    lines=[
                        'Door: [Security Lockdown. Access code required.]',
                        'Lisper: [TRASK has joined your party.] [Left-click this response to go to PARTY SELECTION screen.]',
                        'Carth: This is Carth Onasi on your personal communicator.',
                        'Lisper: View starboard transport module.',
                        'Lisper: Log out.',
                        'Lisper: COMPUTER SLICING TUTORIAL',
                        'Lisper: [Computer] Overload power conduit. (5 spike(s))',
                        'Escape Pod: [This is the last escape pod and your only hope of survival.]',
                        'Lisper: [Use the escape pod.]',
                        'Lisper: [Lie] We are only refugees looking for shelter.',
                    ],
                ),
            ),
        )
        conv = [e['text'] for e in rec.select(kinds=('conversation',), newest_first=False)]
        self.assertTrue(any('Carth said: "This is Carth Onasi' in t for t in conv))
        self.assertTrue(any('[Lie] We are only refugees looking for shelter.' in t for t in conv))
        for forbidden in (
            'Security Lockdown',
            'PARTY SELECTION',
            'View starboard transport module',
            'Log out.',
            'COMPUTER SLICING TUTORIAL',
            '[Computer]',
            'Escape Pod',
            '[Use the escape pod.]',
        ):
            self.assertFalse(any(forbidden in t for t in conv), f'Unexpected UI/computer clutter kept: {forbidden} in {conv}')


class EpistemicAndRepetitionGuards(unittest.TestCase):
    def test_found_out_and_held_messages_guard_pre_discovery_beliefs_and_present_offers(self):
        sys_found, _ = (m['content'] for m in persona.found_out_messages(
            'Kellar',
            ["There's only survivors Kellar, and it's our job to survive"],
            ['Carth said: "This is Carth Onasi on your personal communicator."'],
            'Lisper',
        ))
        self.assertIn('Earlier, Lisper told you the things numbered below, and you took them at their word', sys_found)
        self.assertIn('Only when what you saw or heard plainly goes against it.', sys_found)
        self.assertIn('Something you have merely not seen borne out is not untrue', sys_found)
        self.assertIn('not a lie', sys_found.lower())

        sys_held, _ = (m['content'] for m in persona.held_messages(
            'Kellar',
            'here I have a blaster for you, let me get you sorted out',
            'Nothing has passed between you yet.',
        ))
        self.assertIn('offer', sys_held.lower())

        rf = reader.reading_fields('Kellar')
        self.assertIn('False for feelings, opinions, complaints and remarks about the present', rf)

    def test_repeated_line_catches_semantic_paraphrase_loops_while_preserving_short_and_distinct_lines(self):
        hist = [
            dict(
                role='assistant',
                content="I'm aiming for Tatooine, Lisper – a place far from the war's echo where I might finally breathe easy and let the cough that haunts me fade into the desert wind.",
            ),
        ]
        near_same = "Hey, Lisper. I'm still set on getting us to Tatooine – a quiet spot where I can catch my breath and maybe find something for this cough."
        self.assertIsNotNone(repeated_line(near_same, hist))

        # Distinct follow-up with shared topic word ("medic") is NOT falsely flagged
        med_hist = [dict(role='assistant', content="I'm not a medic; get to the exit.")]
        self.assertIsNone(repeated_line("I'm not a medic, but I patched you up.", med_hist))
        self.assertIsNone(repeated_line('Okay.', med_hist))

    def test_speak_first_drops_unprompted_repeat_if_retry_still_repeats(self):
        line = "Morning, Lisper. What's on your mind?"
        prof = dict(
            name='Kellar',
            personality='',
            sheet=sheet('Kellar'),
            history=[dict(role='assistant', content=line)],
            memories=[],
            actual_build=None,
            build=dict(class_name='soldier', gender='male', skill_priority=[]),
        )
        wire = Wire(reply(json.dumps(dict(say=line))), reply(json.dumps(dict(say=line))))
        got = Player2Client(GAME_ID, opener=wire).speak_first(prof, 'You arrived somewhere.', [], 'Lisper')
        self.assertEqual(got, '')


class MovementDoorsAndAreaSweepTests(unittest.TestCase):
    def test_wall_or_locked_door_oscillation_triggers_unstick_when_gap_never_closes(self):
        made = object.__new__(GameBridge)
        made.host = Port(dict(dumpstate=dict(selected=2)))
        made.guest = Port({})
        made.last_context = dict(
            actions_allowed=True,
            own=dict(id=340, pos=[0.0, 0.0, 0.0]),
            leader=dict(id=2, pos=[14.0, 0.0, 0.0]),
            nearby=[dict(id=88, name='Door', type='door', pos=[2.0, 0.0, 0.0], dist=2.0, open=False, locked=True)],
        )
        self.assertEqual(made.follow(), 'Follow movement queued.')
        # Simulate sliding 0.8m back and forth along a locked door so pos changes > 0.4m, yet gap stays ~14m!
        made.last_context['own']['pos'] = [0.0, 0.8, 0.0]
        made.last_move = 0
        made.follow()
        made.gap_stuck['since'] -= (STUCK_SECONDS * 2 + 0.5)
        made.last_context['own']['pos'] = [0.0, -0.8, 0.0]
        made.last_move = 0
        out = made.follow()
        self.assertEqual(out, 'Stuck: set down beside their partner.')

    def test_observe_marks_empty_only_on_opened_or_looted_containers(self):
        tmp = temp_dir()
        self.addCleanup(tmp.cleanup)
        closed_empty = dict(id=10, name='Crate', tag='c1', type='placeable', pos=[2, 0, 0], locked=False, open=False, hasInventory=True, itemCount=0)
        opened_empty = dict(id=11, name='Metal box', tag='c2', type='placeable', pos=[3, 0, 0], locked=False, open=True, hasInventory=True, itemCount=0)
        opened_full = dict(id=12, name='Footlocker', tag='c3', type='placeable', pos=[4, 0, 0], locked=False, open=True, hasInventory=True, itemCount=2)
        dialog_disp = dict(id=13, name='Supplies', tag='ebo_sup', type='placeable', pos=[5, 0, 0], locked=False, open=False, hasInventory=True, itemCount=1, dialog='ebo_supplies')

        br = object.__new__(GameBridge)
        br.profile = ProfileStore(Path(tmp.name) / 'profile.json')
        br.host = Port(dict(
            dumpstate=dict(screen='in_game', leader=2, nearby=[closed_empty, opened_empty, opened_full, dialog_disp],
                           party=[dict(id=2, name='Lisper', tag='player', pos=[0, 0, 0])]),
            companionstate=dict(playedSeconds=60, module='end_m01aa'),
        ))
        br.guest = Port(dict(
            netstatus=dict(module='end_m01aa', sheet=dict(levelUp=False)),
            coopdump=dict(controlled=340, objects=[dict(id=340, name='Kellar', pos=[1, 0, 0], hp=20, maxhp=20)]),
        ))
        near = {x['id']: x for x in br.observe()['nearby']}
        self.assertNotIn('empty', near[10])  # closed: contents unknown!
        self.assertTrue(near[11].get('empty'))
        self.assertNotIn('empty', near[12])
        self.assertNotIn('container', near[13])  # dialogue placeable (HostLeadsConversation) is not a guest container!

    def test_post_intro_follow_post_action_follow_and_multi_container_sweep(self):
        tmp = temp_dir()
        self.addCleanup(tmp.cleanup)
        prof = ProfileStore(Path(tmp.name) / 'profile.json')
        prof.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
        prof.set_sheet(sheet('Kellar'))
        prof.set_nature(dict(temperament='steady', why=''))

        box1 = dict(id=201, name='Metal box', tag='box1', type='placeable', pos=[2.0, 0.0, 0.0], open=False, locked=False, container=True, dist=2.0)
        lockbox = dict(id=202, name='Lockbox', tag='box2', type='placeable', pos=[3.0, 0.0, 0.0], open=False, locked=True, container=True, dist=3.0)
        box3 = dict(id=203, name='Footlocker', tag='box3', type='placeable', pos=[5.0, 0.0, 0.0], open=False, locked=False, container=True, dist=5.0)

        class SweepBridge(ListBridge):
            def __init__(self):
                super().__init__()
                self.things = [dict(box1), dict(lockbox), dict(box3)]
                self.looted = []

            def take_for_player(self, target_id):
                t = next((x for x in self.things if x['id'] == target_id), None)
                if t is None or t.get('locked'):
                    raise ValueError('it is locked')
                t['open'] = True
                t['empty'] = True
                self.looted.append(target_id)
                return dict(container=t['name'], items=[dict(tpl='g_i_medeqpmnt01', name='Medpac', stack=1)], credits=10)

            def intent(self, intent):
                res = super().intent(intent)
                if intent['kind'] == 'interact':
                    t = next((x for x in self.things if x['id'] == intent['target_id']), None)
                    if t:
                        self.last_attempt = dict(
                            kind='interact', skill=None, id=t['id'], name=t['name'],
                            locked=t.get('locked'), open=t.get('open'), container=bool(t.get('container')),
                            since=time.monotonic(), type='placeable', far=1.0,
                        )
                return res

        class SingleStepMind(Planner):
            def decide(self, profile, message, context, memory=None, talk=False):
                if 'first time' in message:
                    return dict(reply='I am Kellar.', intent=dict(kind='keep', target_id=None, skill=None), then=[], task=None, build=None, remember=[])
                if 'search this room' in message.lower():
                    # Model forgets then/task and only clicks box1!
                    return dict(reply='Searching.', intent=use(box1), then=[], task=None, build=None, remember=[])
                if 'wait here' in message.lower():
                    return dict(reply='Waiting.', intent=dict(kind='wait', target_id=None, skill=None), then=[], task=None, build=None, remember=[])
                return dict(reply='Done.', intent=dict(kind='keep', target_id=None, skill=None), then=[], task=None, build=None, remember=[])

        br = SweepBridge()
        ctrl = Controller(tmp.name, prof, bridge=br, client_factory=SingleStepMind)
        self.addCleanup(lambda: (
            [p.shutdown(wait=True, cancel_futures=True) for p in (
                ctrl.executor, ctrl.early_executor, ctrl.held_executor, ctrl.health_executor, ctrl.memory_executor, ctrl.life_executor, ctrl.table_executor
            )],
            ctrl.close_memory(),
        ))
        ctrl._set(mode='player2')
        ctrl.chance = lambda: 0.99
        ctrl.last_life = float('inf')

        def pump_ctrl(n=6):
            for _ in range(n):
                ctrl.last_observe = 0
                ctrl.last_think = 0
                ctrl.tick()
                deadline = time.monotonic() + 3
                while ctrl.pending and time.monotonic() < deadline:
                    ctrl._finish()
                    time.sleep(0.01)

        # 1. Introduction with 'keep' transitions initial stance to 'follow'
        pump_ctrl(4)
        self.assertTrue(prof.snapshot()['introduced'])
        self.assertEqual(ctrl.intent['kind'], 'follow')

        # 2. Multi-container room search sweeps BOTH unlocked boxes (201 & 203), skips locked 202, and restores 'follow'!
        ctrl._chat('Kellar can you search this room for storage containers')
        while ctrl.pending:
            ctrl._finish()
            time.sleep(0.01)
        for target_box in (box1, box3):
            br.own = [target_box['pos'][0] - 0.5, target_box['pos'][1], 0.0]
            pump_ctrl(6)
        self.assertEqual(br.looted, [201, 203])
        self.assertEqual(ctrl.intent['kind'], 'follow')

        # 3. Negative check: explicit 'wait' stays 'wait'!
        ctrl._chat('Wait here for me.')
        while ctrl.pending:
            ctrl._finish()
            time.sleep(0.01)
        pump_ctrl(3)
        self.assertEqual(ctrl.intent['kind'], 'wait')


if __name__ == '__main__':
    unittest.main()
