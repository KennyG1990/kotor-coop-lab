"""Unit tests for Wave 1 F2 (bench.py): headless workbench weapon & armor upgrading."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402

from kotor_player2 import bench, focus, talk  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.player2 import Player2Client, decision_with_inner  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402


def sample_gear():
    return dict(
        slots=[
            dict(slot=4, name='Main hand', item=dict(tpl='g_w_blstrpstl005', name='Blaster Pistol',
                                                     desc='Upgradeable heavy pistol.')),
        ],
        bag=[
            dict(tpl='g_a_class8005', name='Heavy Battle Armor', desc='Plated suit.', stack=1),
            dict(tpl='g_i_upgrade001', name='Scope', desc='Improves ranged accuracy.', stack=1),
            dict(tpl='g_i_upgrade002', name='Hair Trigger', desc='Widens critical threat.', stack=1),
            dict(tpl='g_i_rawonly99', name='g_i_rawonly99', desc='', stack=1),
        ],
    )


def sample_bench_state():
    return dict(
        open=True, screen=True, kind='workbench', rejection='',
        items=[
            dict(id=501, resref='g_w_blstrpstl005', upgrades=0, slots=[-1, -1, 3, -1]),
            dict(id=502, resref='g_a_class8005', upgrades=3, slots=[1, 2]),  # 0 open slots
            dict(id=503, resref='g_i_rawonly99', upgrades=0, slots=[-1]),    # raw resref name -> stripped
        ],
        parts=['g_i_upgrade001@601', 'g_i_upgrade002@602', 'g_i_rawonly99@603'],
    )


class FakeBenchBridge:
    host = True
    guest = True

    def __init__(self):
        self.bench_opening = None
        self.installed = []
        self.closed = 0
        self.handed_back = []
        self._state = sample_bench_state()

    def bench_state(self):
        return self._state

    def gear(self):
        return sample_gear()

    def bench_install(self, item_id, part_id):
        self.installed.append((item_id, part_id))
        return True, ''

    def bench_close(self):
        self.closed += 1
        return True

    def intent(self, intent):
        if intent['kind'] == 'hand_back':
            self.handed_back.append(intent['skill'])
            return f"Handed over: {intent['skill']}."
        return 'ok'

    def where(self, target_id):
        return dict(id=target_id, name='Workbench', type='placeable', pos=[1.0, 0.0, 0.0])


class FakeBenchClient:
    def __init__(self, game_id):
        pass

    def choose_bench(self, profile, bench_state, gear, recent=(), asked=(), own=None):
        return dict(
            installs=[dict(item_id=501, part_id=601), dict(item_id=501, part_id=602)],
            why='Fitted the scope and hair trigger so the pistol shoots straighter.',
        )


class BenchTests(unittest.TestCase):
    def test_catalogue_maps_localized_names_and_strips_full_or_raw_resref_entries(self):
        cat = bench.bench_catalogue(sample_bench_state(), sample_gear())
        self.assertEqual([i['id'] for i in cat['items']], [501])
        self.assertEqual(cat['items'][0]['name'], 'Blaster Pistol')
        self.assertEqual(cat['items'][0]['open_slots'], 3)
        self.assertEqual(cat['items'][0]['fitted'], 1)
        self.assertEqual([(p['id'], p['name']) for p in cat['parts']], [(601, 'Scope'), (602, 'Hair Trigger')])

        msgs = bench.bench_messages('WHO YOU ARE\nDessa', '', cat, asked=['Mod that pistol.'])
        combined = msgs[0]['content'] + '\n' + msgs[1]['content']
        self.assertIn('Blaster Pistol', combined)
        self.assertIn('Scope', combined)
        self.assertNotIn('g_w_blstrpstl005', combined)
        self.assertNotIn('g_i_upgrade001', combined)
        self.assertNotIn('g_i_rawonly99', combined)

    def test_legal_installs_drops_unknown_ids_duplicate_parts_and_overfilled_slots(self):
        st = dict(
            open=True, kind='workbench',
            items=[dict(id=501, resref='g_w_blstrpstl005', upgrades=0, slots=[-1])],  # only 1 open slot!
            parts=['g_i_upgrade001@601', 'g_i_upgrade002@602'],
        )
        picked = dict(
            installs=[
                dict(item_id=999, part_id=601),   # unknown item
                dict(item_id=501, part_id=999),   # unknown part
                dict(item_id=501, part_id=601),   # valid (uses the 1 open slot + part 601)
                dict(item_id=501, part_id=601),   # duplicate part
                dict(item_id=501, part_id=602),   # no open slots left on 501
            ],
            why='Fitted the scope.',
        )
        got = bench.legal_installs(st, sample_gear(), picked)
        self.assertEqual(got, [(501, 601, 'Blaster Pistol', 'Scope')])

    def test_upgrade_and_hand_back_chain_validation_and_zero_unrelated_prompt_bloat(self):
        dec = decision_with_inner(dict(
            reply='Let me fit those parts at the workbench and pass your blaster back.',
            intent=dict(kind='upgrade', target_id=44, skill=None),
            then=[dict(kind='hand_back', target_id=None, skill='g_w_blstrpstl005')],
            build=None, remember=[],
        ))
        self.assertEqual(dec['intent'], dict(kind='upgrade', target_id=44, skill=None))
        self.assertEqual(dec['then'], [dict(kind='hand_back', target_id=None, skill='g_w_blstrpstl005')])

        profile = dict(name='Dessa', sheet=sheet('Dessa'), history=[], memories=[], actual_build=None,
                       build=dict(class_name='scout', gender='female', skill_priority=['repair']),
                       thoughts=False, bond=dict(trust=40, regard=50))
        client = Player2Client(GAME_ID)
        unrelated_ctx = dict(connected=True, actions_allowed=True, nearby=[], _focus={'party'})
        sys_unrelated = client._decision_request(profile, 'How is Carth holding up?', unrelated_ctx)[0][0]['content']
        self.assertNotIn('- upgrade: walk to a nearby Workbench', sys_unrelated)

        wb_ctx = dict(connected=True, actions_allowed=True,
                      nearby=[dict(id=44, name='Workbench', type='placeable', dist=2.5)],
                      _focus=set())
        reading = dict(ask='trifle', attempt='direct')
        keys = focus.chosen(set(), wb_ctx, reading, False)
        self.assertIn('bench', keys)

    def test_watch_executes_bench_session_and_drives_upgrade_then_hand_back_plan(self):
        temp = temp_dir()
        try:
            root = Path(temp.name)
            store = ProfileStore(root / 'profile.json')
            store.configure({'game_client_id': GAME_ID})
            store.set_sheet(sheet('Dessa'))
            store.mark_introduced()
            bridge = FakeBenchBridge()
            ctrl = Controller(root, store, bridge=bridge, client_factory=FakeBenchClient)
            ctrl.state['mode'] = 'player2'
            ctx = dict(
                connected=True, actions_allowed=True, fighting=False, module='ebo_m12aa',
                own=dict(id=1, name='Dessa', pos=[0.0, 0.0, 0.0]),
                leader=dict(id=2, name='Kaela', pos=[1.0, 0.0, 0.0]),
                nearby=[dict(id=44, name='Workbench', type='placeable', pos=[1.0, 0.0, 0.0], dist=1.0)],
            )
            ctrl.state['context'] = ctx
            ctrl.state['gear'] = sample_gear()

            bridge.bench_opening = dict(target_id=44, name='Workbench', since=10.0, far=1.0, asked='Upgrade and return.')
            ctrl._plan_begin(dict(kind='upgrade', target_id=44, skill=None),
                             [dict(kind='hand_back', target_id=None, skill='g_w_blstrpstl005')], 10.0)

            bench.watch(ctrl, ctx, 10.5)
            self.assertEqual(ctrl.bench_session['phase'], 'choosing')
            deadline = time.monotonic() + 3.0
            while not ctrl.bench_session['future'].done() and time.monotonic() < deadline:
                time.sleep(0.02)
            bench.watch(ctrl, ctx, 11.0)
            self.assertIsNone(ctrl.bench_session)
            self.assertEqual(bridge.installed, [(501, 601), (501, 602)])
            self.assertEqual(bridge.closed, 1)

            # Next plan tick runs hand_back!
            ctrl._plan_tick(ctx, 11.1)
            self.assertEqual(bridge.handed_back, ['g_w_blstrpstl005'])
            ctrl._plan_tick(ctx, 11.2)
            self.assertIsNone(ctrl.step)

            notes = [e['text'] for e in ctrl._memory().select(kinds=('noted',), newest_first=False)]
            self.assertTrue(any('upgraded Blaster Pistol with Scope and Blaster Pistol with Hair Trigger' in n for n in notes))
            self.assertTrue(any('handed Blaster Pistol to their partner' in n for n in notes))
            ctrl.close_memory()
        finally:
            temp.cleanup()

    def test_talk_exchange_includes_workbench_row_without_exceeding_seven_rows(self):
        options = [dict(label=f'Opt {i}', line=f'Line {i}.', attempt='none', hard='easy') for i in range(4)]
        extra = [(dict(label=bench.BENCH_TALK_LABEL, line=bench.BENCH_TALK_SAID, end=True),
                  dict(kind='bench', target_id=44))]
        spec, rows = talk.exchange('Ready.', options, give=True, journal=True, extra=extra)
        self.assertLessEqual(len(spec['options']), talk.ROWS)
        self.assertTrue(any(r['kind'] == 'bench' and r['target_id'] == 44 for r in rows))


if __name__ == '__main__':
    unittest.main()
