from pathlib import Path
import shutil
import unittest
import uuid

from test_character_sheet import sheet
from kotor_player2 import pack_ui
from kotor_player2.controller import Controller
from kotor_player2.profile import ProfileStore

ROOT = Path(__file__).resolve().parents[1]


class FakeConsole:
    def __init__(self):
        self.commands = []

    def cmd(self, line):
        self.commands.append(line)
        return dict(output=[])

    def state(self, line='netstatus'):
        return dict(clients=[])


class FakePackBridge:
    def __init__(self):
        self.host = FakeConsole()
        self.guest = FakeConsole()
        self.gear_tick = 1
        self.marked = []
        self.queued_events = []
        self._host_items = dict(items=[])
        self._gear = dict(
            slots=[
                dict(slot=1, item=dict(tpl='g_a_class4001', name='Combat Suit')),
                dict(slot=4, item=dict(tpl='g_w_blstrpstl001', name='Blaster Pistol')),
            ],
            bag=[
                dict(tpl='g_i_medeqpmnt01', name='Medpac', stack=2, slots=[]),
            ],
            credits=55,
        )

    def pack_mark(self, on=True):
        self.marked.append(bool(on))
        return True

    def pack_events(self):
        out = list(self.queued_events)
        self.queued_events.clear()
        return out

    def gear(self):
        return dict(self._gear)

    def host_items(self):
        return dict(self._host_items)


class FakePackClient:
    def __init__(self, game_id):
        self.game_id = game_id


class PackUiTests(unittest.TestCase):
    def setUp(self):
        self.scratch = ROOT / '.scratch' / f'test-pack-ui-{uuid.uuid4().hex[:8]}'
        self.scratch.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.scratch, ignore_errors=True)

    @staticmethod
    def _close_ctrl(ctrl):
        ctrl.close_memory()
        for attr in ('executor', 'health_executor', 'memory_executor', 'early_executor',
                     'held_executor', 'life_executor', 'table_executor'):
            ex = getattr(ctrl, attr, None)
            if ex is not None:
                ex.shutdown(wait=False)

    def _make_controller(self, equipment='companion'):
        store = ProfileStore(self.scratch / 'Dessa.json')
        store.configure({
            'game_client_id': '12345678-1234-4234-8234-123456789abc',
            'equipment': equipment,
        })
        store.set_sheet(sheet('Dessa'))
        bridge = FakePackBridge()
        ctrl = Controller(ROOT, store, bridge=bridge, client_factory=FakePackClient)
        ctrl.state['mode'] = 'player2'
        ctrl.state['connected'] = True
        return ctrl, store, bridge

    def test_coalesce_meddling_summarizes_undress_replace_and_cancels_accidental_undo(self):
        # Undressing body armor -> explicit in-world undress clause
        clauses = pack_ui.coalesce_meddling([
            dict(guest='Dessa', kind='unequipped', tpl='g_a_class4001', name='Combat Suit', slot=1),
        ])
        self.assertEqual(clauses, ['took Combat Suit off you and left you without armor or outer clothes'])

        # Undressing main hand weapon -> unarmed clause
        clauses = pack_ui.coalesce_meddling([
            dict(guest='Dessa', kind='unequipped', tpl='g_w_blstrpstl001', name='Blaster Pistol', slot=4),
        ])
        self.assertEqual(clauses, ['took Blaster Pistol out of your hand and left you unarmed'])

        # Swapping armor in one menu visit -> single combined replacement clause
        clauses = pack_ui.coalesce_meddling([
            dict(guest='Dessa', kind='unequipped', tpl='g_a_class4001', name='Combat Suit', slot=1),
            dict(guest='Dessa', kind='equipped', tpl='g_a_clothes01', name='Clothing', slot=1),
        ])
        self.assertEqual(clauses, ['took off your Combat Suit and put Clothing on you'])

        # Taking off and putting the exact same armor right back on before closing -> cancelled out
        clauses = pack_ui.coalesce_meddling([
            dict(guest='Dessa', kind='unequipped', tpl='g_a_class4001', name='Combat Suit', slot=1),
            dict(guest='Dessa', kind='equipped', tpl='g_a_class4001', name='Combat Suit', slot=1),
        ])
        self.assertEqual(clauses, [])

        # Putting an item in their pack and immediately taking that same item back -> cancelled out
        clauses = pack_ui.coalesce_meddling([
            dict(guest='Dessa', kind='gave', tpl='g_i_medeqpmnt01', name='Medpac', slot=-1),
            dict(guest='Dessa', kind='took', tpl='g_i_medeqpmnt01', name='Medpac', slot=-1),
        ])
        self.assertEqual(clauses, [])

        # Pure gift -> no meddling complaint
        clauses = pack_ui.coalesce_meddling([
            dict(guest='Dessa', kind='gave', tpl='g_w_blstrpstl005', name="Bendak's Blaster", slot=-1),
        ])
        self.assertEqual(clauses, [])

    def test_build_meddling_prompt_is_stage_direction_without_ui_jargon(self):
        prompt = pack_ui.build_meddling_prompt(
            'Kaela', 'Dessa',
            ['took Combat Suit off you and left you without armor or outer clothes'],
        )
        self.assertTrue(prompt.startswith('['))
        self.assertTrue(prompt.endswith(']'))
        self.assertIn('Kaela', prompt)
        self.assertIn('choose your own gear', prompt)
        self.assertIn('took Combat Suit off you and left you without armor or outer clothes', prompt)
        self.assertIn('never mention menus, screens, slots, or game controls', prompt)

    def test_watch_marks_pack_records_ledger_locks_gear_and_fires_callout_on_menu_close(self):
        ctrl, store, bridge = self._make_controller(equipment='companion')
        try:
            menu_ctx = dict(connected=True, actions_allowed=False, module='ebo_m12aa', leader=dict(id=2, name='Kaela'))
            # While the player is in the Equipment screen, they strip Dessa's Combat Suit and take a Medpac.
            bridge._gear = dict(
                slots=[dict(slot=4, item=dict(tpl='g_w_blstrpstl001', name='Blaster Pistol'))],
                bag=[
                    dict(tpl='g_a_class4001', name='Combat Suit', stack=1, slots=[1]),
                    dict(tpl='g_i_medeqpmnt01', name='Medpac', stack=1, slots=[]),
                ],
                credits=55,
            )
            bridge.queued_events.extend([
                dict(guest='Dessa', kind='unequipped', tpl='g_a_class4001', name='Combat Suit', slot=1),
                dict(guest='Dessa', kind='took', tpl='g_i_medeqpmnt01', name='Medpac', slot=-1),
            ])

            pack_ui.watch(ctrl, menu_ctx, 100.0)
            self.assertEqual(bridge.marked, [True])
            # Still inside the menu (actions_allowed == False): no reaction queued yet,
            # while ledger, memory, gear_considered, and armed_after are already updated!
            self.assertEqual(ctrl.peer_waiting, [])
            self.assertEqual(ctrl.gear_considered, ctrl._gear_stamp(bridge._gear))
            self.assertGreaterEqual(ctrl.armed_after, 140.0)
            passed = store.snapshot().get('passed') or []
            self.assertTrue(any(p.get('way') == 'to_partner' and p.get('what') == 'Medpac' for p in passed))
            notes = [e['text'] for e in ctrl._memory().select(kinds=('noted',), limit=10)]
            self.assertTrue(any('took Combat Suit off Dessa' in n for n in notes))
            self.assertTrue(any("took Medpac from Dessa's pack" in n for n in notes))

            # Player closes the menu back to live gameplay -> batched reaction fires once after settle!
            live_ctx = dict(menu_ctx, actions_allowed=True)
            pack_ui.watch(ctrl, live_ctx, 100.5)
            self.assertEqual(ctrl.peer_waiting, [])  # within settle window
            pack_ui.watch(ctrl, live_ctx, 101.5)
            self.assertEqual(len(ctrl.peer_waiting), 1)
            self.assertIn('took Combat Suit off you', ctrl.peer_waiting[0])
            self.assertIn('took Medpac out of your pack', ctrl.peer_waiting[0])

            # Turning off / resetting unmarks host so friend seats stay private.
            pack_ui.reset(ctrl, unmark_host=True)
            self.assertEqual(bridge.marked, [True, False])
        finally:
            self._close_ctrl(ctrl)

    def test_watch_stays_quiet_when_player_chooses_equipment_or_only_gives_gift(self):
        ctrl, store, bridge = self._make_controller(equipment='player')
        try:
            menu_ctx = dict(connected=True, actions_allowed=False, module='ebo_m12aa', leader=dict(id=2, name='Kaela'))
            bridge.queued_events.append(
                dict(guest='Dessa', kind='unequipped', tpl='g_a_class4001', name='Combat Suit', slot=1)
            )
            pack_ui.watch(ctrl, menu_ctx, 200.0)
            pack_ui.watch(ctrl, dict(menu_ctx, actions_allowed=True), 202.0)
            self.assertEqual(ctrl.peer_waiting, [])

            # Now switch policy to 'companion' and give a gift via Give to Dessa -> ledger recorded,
            # gear_considered left unlocked so Dessa can choose to wear the gift, and no complaint!
            store.configure({'equipment': 'companion'})
            ctrl.gear_considered = ('prior-stamp', ())
            bridge.queued_events.append(
                dict(guest='Dessa', kind='gave', tpl='g_w_blstrpstl005', name="Bendak's Blaster", slot=-1)
            )
            pack_ui.watch(ctrl, menu_ctx, 210.0)
            self.assertEqual(ctrl.gear_considered, ('prior-stamp', ()))
            passed = store.snapshot().get('passed') or []
            self.assertTrue(any(p.get('way') == 'to_them' and p.get('what') == "Bendak's Blaster" for p in passed))
            pack_ui.watch(ctrl, dict(menu_ctx, actions_allowed=True), 212.0)
            self.assertEqual(ctrl.peer_waiting, [])
        finally:
            self._close_ctrl(ctrl)


if __name__ == '__main__':
    unittest.main()
