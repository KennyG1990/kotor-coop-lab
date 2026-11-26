import json
from pathlib import Path
import shutil
import unittest
import uuid

from test_character_sheet import sheet
from kotor_player2 import compiler, retire, talk
from kotor_player2.company import Company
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


class FakeBridge:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.host = FakeConsole()
        self.guest = FakeConsole()
        self.last_place = dict(module='ebo_m12aa', areaName='Ebon Hawk', playedSeconds=340, tag='oldstore.0', player='Kaela')
        self.handed_back = []
        self.forgotten = []
        self.left = 0
        self.closed_talk = 0
        self.marks = []
        self.said = []
        self.talk_specs = []
        self._gear = dict(
            slots=[
                dict(slot=1, item=dict(tpl='g_a_clothes01', name='Clothing')),
                dict(slot=4, item=dict(tpl='g_w_blstrpstl005', name="Bendak's Blaster")),
            ],
            bag=[
                dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', stack=1, slots=[4]),
                dict(tpl='g_i_medeqpmnt01', name='Medpac', stack=3, slots=[]),
            ],
        )

    def gear(self):
        return self._gear

    def hand_back(self, tpl):
        self.handed_back.append(tpl)
        return f'Handed over: {tpl}.'

    def leave(self):
        self.left += 1
        self.guest = None
        return True

    def forget_seat(self, name):
        self.forgotten.append(name)
        return True

    def body_file(self, name):
        return self.folder / f'coop_guest_{name}.bin'

    def where_in_journey(self):
        return dict(self.last_place)

    def mark_save(self, mark):
        self.marks.append(mark)
        self.last_place['tag'] = mark
        return True

    def player_stats(self):
        return dict(tag='p_kaela')

    def talk_open(self, encoded):
        self.talk_specs.append(encoded)
        return dict(opened=len(self.talk_specs), running=True)

    def talk_close(self):
        self.closed_talk += 1


class FakeRetireClient:
    def __init__(self, game_id):
        self.game_id = game_id
        self.calls = []

    def part_ways_farewell(self, profile, partner='', place_name=''):
        self.calls.append((profile['name'], partner, place_name))
        return f'Keep your head down out there, {partner}. It was a good run.'

    def create_sheet(self, seed):
        s = sheet(seed.get('name') or 'Marn')
        s['identity']['homeworld'] = 'Onderon'
        s['identity']['occupation'] = 'Hull breacher'
        return s


class RetireTests(unittest.TestCase):
    def setUp(self):
        self.scratch = ROOT / '.scratch' / f'test-retire-{uuid.uuid4().hex[:8]}'
        self.scratch.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.scratch, ignore_errors=True)

    def test_safe_hub_gate_blocks_combat_and_dungeons_and_allows_ebon_hawk_and_cantinas(self):
        prof = dict(sheet=sheet('Dessa'))
        self.assertFalse(retire.can_part_ways(prof, dict(module='end_m01aa', connected=True, fighting=False)))
        self.assertFalse(retire.can_part_ways(prof, dict(module='danm13', connected=True, fighting=False),
                                              dict(areaName='Jedi Enclave')))
        self.assertFalse(retire.can_part_ways(prof, dict(module='ebo_m12aa', connected=True, fighting=True)))
        self.assertFalse(retire.can_part_ways(prof, dict(module='ebo_m12aa', connected=False, fighting=False)))
        self.assertFalse(retire.can_part_ways(dict(sheet=None), dict(module='ebo_m12aa', connected=True, fighting=False)))

        self.assertTrue(retire.can_part_ways(prof, dict(module='ebo_m12aa', connected=True, fighting=False)))
        self.assertTrue(retire.can_part_ways(prof, dict(module='tar_m02ab', connected=True, fighting=False)))
        self.assertTrue(retire.can_part_ways(prof, dict(module='tat_m17ae', connected=True, fighting=False)))
        self.assertTrue(retire.can_part_ways(prof, dict(module='unk_mod', connected=True, fighting=False),
                                             dict(areaName='Upper City Cantina')))

    def test_confirm_exchange_and_part_ways_row_fit_seven_row_screen_cap(self):
        spec, rows = retire.confirm_exchange('Dessa', player_tag='p_kaela')
        self.assertEqual([r['kind'] for r in rows], ['retire_confirm', 'back', 'leave'])
        self.assertLessEqual(len(rows), talk.ROWS)
        self.assertIn('Dessa', spec['line'])

        s_spec, s_rows = talk.exchange(
            'Quiet cantina.',
            [dict(label=f'Opt {i}', line=f'Line {i}.', attempt='none', hard='easy') for i in range(4)],
            player_tag='p_kaela',
            give=True,
            extra=[(dict(label=retire.PART_LABEL, line=retire.PART_SAID), dict(kind='retire_ask'))],
        )
        self.assertLessEqual(len(s_rows), talk.ROWS)
        self.assertTrue(any(r['kind'] == 'retire_ask' for r in s_rows))

    def test_loaned_items_returns_only_net_player_loaned_gear_not_starter_kit(self):
        store = ProfileStore(self.scratch / 'profile.json')
        store.set_sheet(sheet('Dessa'))
        store.passed_over('to_them', what="Bendak's Blaster", how='handed')
        store.passed_over('to_them', what='Scope', how='handed')
        store.passed_over('to_partner', what='Scope', how='handed')
        gear = dict(
            slots=[
                dict(slot=1, item=dict(tpl='g_a_clothes01', name='Clothing')),
                dict(slot=4, item=dict(tpl='g_w_blstrpstl005', name="Bendak's Blaster")),
            ],
            bag=[
                dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', stack=1),
                dict(tpl='g_i_upgrade001', name='Scope', stack=1),
            ],
        )
        returned = retire.loaned_items_to_return(store.snapshot(), gear)
        self.assertEqual(returned, [dict(tpl='g_w_blstrpstl005', name="Bendak's Blaster")])

    def test_gallery_archive_strips_hidden_jedi_roll_and_unshared_secrets(self):
        store = ProfileStore(self.scratch / 'profile.json')
        s = sheet('Dessa')
        s['history']['secret'] = 'Hidden heist vault coordinates'
        store.set_sheet(s, sensitive=True)
        with store.lock:
            store.data['diary'] = [dict(n=1, title='Taris rain', place='South Apartments', entry='Long watch tonight.')]
            store.data['life'] = dict(
                hidden=dict(sensitive=True, truth='Never shown'),
                chapters=dict(trade=dict(title='Corellia docks', happened='Secret dockyard fire', public='Routine cargo work')),
                told=dict(trade=[dict(said='Worked routine cargo shifts.', played=60, cover=True)]),
            )
            store._save()
        own_sheet = dict(classes=[dict(name='Scout', level=3), dict(name='Jedi Consular', level=1)])
        entry = retire.archive_companion(
            self.scratch,
            store.snapshot(),
            own_sheet=own_sheet,
            place=dict(module='ebo_m12aa', areaName='Ebon Hawk'),
            farewell='Until the next port.',
            returned_items=["Bendak's Blaster"],
        )
        raw = json.dumps(retire.load_gallery(self.scratch))
        self.assertEqual(entry['name'], 'Dessa')
        self.assertEqual(entry['classes'], 'Scout 3 / Jedi Consular 1')
        self.assertTrue(entry['jedi'])
        self.assertEqual(entry['parted_at']['place'], 'the Ebon Hawk')
        self.assertNotIn('_jedi_roll', raw)
        self.assertNotIn('Hidden heist vault coordinates', raw)
        self.assertNotIn('Secret dockyard fire', raw)
        self.assertIn('Worked routine cargo shifts.', raw)
        self.assertIn('Long watch tonight.', raw)

    def test_farewell_messages_compiled_within_stage2_allowance(self):
        msgs, trace = retire.farewell_messages('WHO YOU ARE\nDessa, salvage rigger.', 'Dessa',
                                               partner='Kaela', place_name='the Ebon Hawk')
        self.assertEqual(trace['budget'], compiler.allowance('companion_part_ways'))
        self.assertLessEqual(sum(len(m['content']) for m in msgs), compiler.allowance('companion_part_ways'))

    def test_full_controller_part_ways_archives_returns_gear_forgets_seat_and_recruits_new_companion(self):
        store = ProfileStore(self.scratch / 'profile.json')
        store.configure({'game_client_id': '12345678-1234-4234-8234-123456789abc', 'equipment': 'player'})
        store.set_sheet(sheet('Dessa'), sensitive=True)
        store.passed_over('to_them', what="Bendak's Blaster", how='handed')

        bridge = FakeBridge(self.scratch)
        bridge.body_file('Dessa').write_bytes(b'GFF-BODY-BYTES')
        clients = []

        def factory(gid):
            c = FakeRetireClient(gid)
            clients.append(c)
            return c

        ctrl = Controller(ROOT, store, bridge=bridge, client_factory=factory)
        try:
            ctrl._handle('mode', 'player2')
            ctx = dict(module='ebo_m12aa', connected=True, fighting=False, actions_allowed=True,
                       leader=dict(id=1, name='Kaela'),
                       own_sheet=dict(classes=[dict(name='Scout', level=3)]))
            ctrl._set(context=ctx, connected=True, gear=bridge.gear())
            ctrl._memory().append('noted', 'Dessa opened a locker.', how='saw', module='ebo_m12aa')
            ctrl._timeline().keep(0, 300, dict(name='Dessa', sheet=store.snapshot()['sheet']))

            extra = ctrl._talk_extra_rows()
            self.assertTrue(any(r['kind'] == 'retire_ask' for _, r in extra))

            ctrl._start_part_ways(ctx)
            ctrl.pending[0].result(timeout=5)
            ctrl._finish()

            self.assertEqual(bridge.handed_back, ['g_w_blstrpstl005'])
            self.assertEqual(bridge.left, 1)
            self.assertEqual(bridge.forgotten, ['Dessa'])
            self.assertFalse(bridge.body_file('Dessa').exists())
            self.assertEqual(len(list(self.scratch.glob('coop_guest_Dessa-retired-*.bin'))), 1)
            self.assertEqual(len(list(self.scratch.glob('*-retired-*.sqlite'))), 1)
            self.assertEqual(len(list(self.scratch.glob('*-archived-*.sqlite'))), 1)

            snap = ctrl.snapshot()
            self.assertIsNone(snap['profile']['sheet'])
            self.assertEqual(snap['profile']['equipment'], 'player')
            self.assertTrue(ctrl.make_in_game)
            self.assertEqual(len(snap['past_gallery']), 1)
            self.assertEqual(snap['past_gallery'][0]['name'], 'Dessa')
            self.assertEqual(snap['past_gallery'][0]['returned_items'], ["Bendak's Blaster"])
            self.assertNotIn('_jedi_roll', json.dumps(snap))

            # Now create a brand-new companion on the same save and verify journey mark stays synced without wiping Marn
            ctrl._handle('create', dict(name='Marn', gender='male', class_name='soldier'))
            ctrl.pending[0].result(timeout=5)
            ctrl._finish()
            self.assertEqual(ctrl.snapshot()['profile']['name'], 'Marn')
            self.assertIsNotNone(ctrl.snapshot()['profile']['sheet'])
            self.assertFalse(ctrl._journey(0.0))
            self.assertEqual(ctrl.snapshot()['profile']['name'], 'Marn')
        finally:
            ctrl.close_memory()
            ctrl.executor.shutdown(wait=False)
            ctrl.health_executor.shutdown(wait=False)
            ctrl.memory_executor.shutdown(wait=False)
            ctrl.early_executor.shutdown(wait=False)
            ctrl.held_executor.shutdown(wait=False)
            ctrl.life_executor.shutdown(wait=False)
            ctrl.table_executor.shutdown(wait=False)

    def test_company_depart_and_ui_html_gallery_elements(self):
        comp = Company()
        comp.join('Dessa')
        comp.join('Korr')
        raw = comp.compose_mark('Korr', 's2.0', comp.compose_mark('Dessa', 's1.0', ''))
        comp.depart('Dessa')
        self.assertEqual(comp.members, ['Korr'])
        self.assertEqual(comp.drop_mark('Dessa', raw), 'Korr=s2.0')

        html = (ROOT / 'kotor_player2' / 'ui.html').read_text(encoding='utf-8')
        self.assertIn('id="gallery-wrap"', html)
        self.assertIn('showGallery(s.past_gallery)', html)


if __name__ == '__main__':
    unittest.main()
