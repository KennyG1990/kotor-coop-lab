"""Unit & negative-path tests for Wave 7 (`F19`–`F22`):
- `kotor_player2/quest_journal.py` (`F19` native Quest Log sync & idempotent stamps)
- `kotor_player2/legends.py` (`F20` cross-playthrough Shared Galaxy Cantina Legends)
- `kotor_player2/epilogue.py` (`F21` End-Credits Epilogue & Shareable HTML Chronicle Card)
- `kotor_player2/banter.py` (`F22` Canon Party Banter, Homeworld Homecoming & Security-Camera Co-Op)
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import banter, epilogue, legends, quest_journal  # noqa: E402


class QuestJournalTests(unittest.TestCase):
    def test_active_progress_and_completed_quest_payloads_and_stamps(self):
        quest_open = dict(
            about='the Telos evacuation transport',
            title='Ghosts of Telos',
            leads=[
                dict(id='L1', kind='world', planet='Tatooine', why='An old quartermaster settled in Anchorhead.', done=False),
                dict(id='L2', kind='foe', name='Sith Trooper', count=3, progress=1, why='Check patrol logs.', done=False),
            ],
            begun=100, last=100, ended=0, done=False, lapsed=False, changed='',
        )
        p1 = quest_journal.format_journal_payload('Dessa', quest_open)
        self.assertEqual(p1['plot_id'], 'p2q_dessa_ghosts_of_telos')
        self.assertEqual(p1['title'], 'Dessa: Ghosts of Telos')
        self.assertEqual(p1['state'], 10)
        self.assertFalse(p1['completed'])
        self.assertEqual(p1['planet_id'], 6)  # Tatooine
        self.assertIn('[Open] Set foot on Tatooine', p1['text'])
        self.assertIn('[1/3]', p1['text'])

        # Complete first lead -> state advances from 10 to 20 and stamp changes
        quest_mid = dict(quest_open, leads=[dict(quest_open['leads'][0], done=True), quest_open['leads'][1]])
        p2 = quest_journal.format_journal_payload('Dessa', quest_mid)
        self.assertEqual(p2['state'], 20)
        self.assertNotEqual(quest_journal.stamp_for(p1), quest_journal.stamp_for(p2))

        # Finish quest -> state 100, completed=True, includes companion's changed words
        quest_done = dict(
            quest_mid,
            leads=[dict(l, done=True) for l in quest_mid['leads']],
            done=True,
            changed='I stopped blaming the pilot for closing the blast doors.',
        )
        p3 = quest_journal.format_journal_payload('Dessa', quest_done)
        self.assertEqual(p3['state'], 100)
        self.assertTrue(p3['completed'])
        self.assertIn('stopped blaming the pilot', p3['text'])

        # Negative check: malformed quest returns None
        self.assertIsNone(quest_journal.format_journal_payload('Dessa', {'bad': True}))


class CantinaLegendsTests(unittest.TestCase):
    def test_picks_past_companion_excluding_active_and_builds_jedi_or_spacer_gear(self):
        gallery = [
            dict(name='Dessa', gender='female', classes='Scout 1 / Jedi Consular 3', became_jedi=True,
                 alignment=dict(value=82, side='light'), homeworld='Corellia', occupation='medic'),
            dict(name='Marn', gender='male', classes='Soldier 4', became_jedi=False,
                 alignment=dict(value=25, side='dark'), homeworld='Nar Shaddaa', occupation='enforcer'),
        ]
        # Negative check: non-cantina module returns None
        self.assertIsNone(legends.pick_legend_for_cantina(gallery, current_companion_name='Vex', module='end_m01aa'))
        # Negative check: if only gallery entry matches current active companion, never spawns a clone!
        self.assertIsNone(legends.pick_legend_for_cantina([gallery[0]], current_companion_name='Dessa', module='tat_m17ae'))

        picked = legends.pick_legend_for_cantina([gallery[0]], current_companion_name='Marn', module='tat_m17ae')
        self.assertEqual(picked['name'], 'Dessa')
        spec = legends.spawn_spec_for(picked)
        self.assertEqual(spec['tag'], 'p2legend_dessa')
        self.assertEqual(spec['armor_tpl'], 'g_a_clothes01')
        self.assertEqual(spec['weapon_tpl'], 'g_w_vbroswrd01')
        self.assertEqual(legends.clean_cantina_name("Taris - Javyar's Cantina"), "Javyar's Cantina")
        self.assertEqual(legends.clean_cantina_name('Tatooine - Hunting Lodge'), 'the Hunting Lodge')

        script = legends.fallback_legend_script(picked, cantina_name='Anchorhead Cantina')
        checked = legends.check_legend_script(script, name='Dessa')
        self.assertIn('Dessa', checked['datapad_title'])
        self.assertTrue(checked['datapad_body'].endswith('— Dessa'))
        exch, rows = legends.build_greeting_exchange(checked)
        self.assertEqual([r['kind'] for r in rows], ['legend_story', 'legend_datapad', 'leave'])
        self.assertEqual(len(exch['options']), 3)


class EpilogueAndChronicleCardTests(unittest.TestCase):
    def test_epilogue_credits_wrapping_and_chronicle_html_escaping(self):
        profile = dict(
            name='Dessa',
            sheet=dict(identity=dict(name='Dessa', homeworld='Corellia', occupation='field medic')),
            alignment=dict(value=85, why='Mercy first.'),
            bond=dict(trust=78, regard=80),
            jedi=dict(status='jedi'),
            quest=dict(title='Ghosts of Telos', done=True, changed='Let go of old survivor guilt.'),
        )
        facts = epilogue.journey_facts(profile, partner='Revan', record_highlights=['Escaped Taris bombardment together.'])
        self.assertTrue(facts['awakened'])
        fb = epilogue.fallback_epilogue(facts)
        checked = epilogue.check_epilogue(fb, name='Dessa')
        lines = epilogue.format_credits_lines('Dessa', checked, width=48)
        self.assertEqual(lines[0], 'KOTOR: UNSCRIPTED — COMPANION CHRONICLE')
        self.assertTrue(all(len(line) <= 72 for line in lines))

        # Negative XSS/HTML check on Chronicle Card export
        card_html = epilogue.render_chronicle_card_html(dict(
            name='Dessa <script>alert(1)</script>',
            occupation='Medic',
            homeworld='Corellia',
            classes='Scout 2 / Jedi Consular 4',
            alignment=dict(value=85, side='light'),
            bond=dict(words='Trusted with their life.'),
            epilogue_paragraphs=checked['paragraphs'],
        ))
        self.assertNotIn('<script>alert(1)</script>', card_html)
        self.assertIn('&lt;script&gt;', card_html)
        self.assertIn('Scout 2 / Jedi Consular 4', card_html)


class BanterAndHomecomingTests(unittest.TestCase):
    def test_canon_banter_cooldown_dedup_and_homecoming_match(self):
        state = {}
        # Non-canon speaker ignored
        self.assertFalse(banter.can_fire_banter(
            state, now=1000.0, speaker='Sith Guard',
            line_text='Hold right there in the name of Malak!', party_with_you=['Bastila'],
        ))
        # Canon party speaker present -> allowed
        self.assertTrue(banter.can_fire_banter(
            state, now=1000.0, speaker='Bastila',
            line_text='We cannot afford reckless distractions on a world like this.',
            party_with_you=['Bastila'],
        ))
        state = banter.record_banter_fired(
            state, now=1000.0, speaker='Bastila',
            line_text='We cannot afford reckless distractions on a world like this.',
        )
        # Cooldown blocks immediate second banter
        self.assertFalse(banter.can_fire_banter(
            state, now=1100.0, speaker='Carth',
            line_text='Something about this docking bay feels like an ambush.',
            party_with_you=['Bastila', 'Carth'],
        ))
        # After cooldown, duplicate line is still blocked, new line allowed
        self.assertFalse(banter.can_fire_banter(
            state, now=1600.0, speaker='Bastila',
            line_text='We cannot afford reckless distractions on a world like this.',
            party_with_you=['Bastila'],
        ))
        self.assertTrue(banter.can_fire_banter(
            state, now=1600.0, speaker='Bastila',
            line_text='Keep your focus; the Dark Side lingers in these ruins.',
            party_with_you=['Bastila'],
        ))

        # Homecoming matches once per planet
        prof = dict(sheet=dict(identity=dict(homeworld='Anchorhead, Tatooine')))
        self.assertEqual(banter.check_homecoming_due(prof, 'Tatooine', greeted_planets=()), 'Anchorhead, Tatooine')
        self.assertIsNone(banter.check_homecoming_due(prof, 'Tatooine', greeted_planets=('Tatooine',)))
        self.assertIsNone(banter.check_homecoming_due(prof, 'Manaan', greeted_planets=()))


class Wave7WatcherAndLauncherTests(unittest.TestCase):
    def test_controller_watchers_and_launcher_chronicle_endpoints(self):
        from concurrent.futures import ThreadPoolExecutor
        import json
        import tempfile
        import urllib.request
        from kotor_player2 import launcher_app, retire

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p2_dir = root / 'local' / 'player2'
            p2_dir.mkdir(parents=True)

            # 1. Archive a Jedi companion ('Dessa') and verify epilogue enrichment in past-gallery.json
            dessa_prof = dict(
                name='Dessa',
                build=dict(class_name='scout', gender='female'),
                sheet=dict(
                    identity=dict(name='Dessa', age=27, homeworld='Corellia', occupation='medic', voice='warm'),
                    history=dict(summary='Saved refugees from a burning orbital dock.'),
                ),
                alignment=dict(value=84, why='Stands for the helpless.'),
                bond=dict(trust=80, regard=82),
                jedi=dict(status='jedi'),
                played=5400.0,
            )
            saved = retire.archive_companion(
                p2_dir, dessa_prof,
                own_sheet=dict(classes=[dict(name='Scout', level=2), dict(name='Jedi Consular', level=4)]),
                place=dict(module='ebo_m12aa', player='Revan'),
                farewell='May the Force keep you whole, Revan.',
            )
            self.assertTrue(saved['jedi'])
            self.assertTrue(saved['epilogue_headline'])
            self.assertGreaterEqual(len(saved['epilogue_paragraphs']), 2)

            # 2. Fake controller/bridge harness exercising quest_journal, legends, and epilogue watchers
            calls = dict(journal=[], legends=[], talks=[], datapads=[], epilogues=[], told=[])

            class StubBridge:
                host = True
                guest = True
                last_place = dict(areaName='Anchorhead Cantina', player='Revan', dialog=dict(lines=[]))
                own_sheet = dict(classes=[dict(name='Soldier', level=5)])

                def upsert_journal_quest(self, payload):
                    calls['journal'].append(payload)
                    return dict(ok=True)

                def spawn_legend(self, spec):
                    calls['legends'].append(spec)
                    return dict(ok=True, id=777, tag=spec['tag'], name=spec['name'])

                def player_stats(self):
                    return dict(tag='PLAYER')

                def talk_open_with(self, owner, spec_word):
                    calls['talks'].append((owner, spec_word))
                    return dict(opened=len(calls['talks']), running=True)

                def talk_state(self):
                    return self._talk_state

                def write_datapad(self, title, body, tag=''):
                    calls['datapads'].append(dict(title=title, body=body, tag=tag))
                    return dict(ok=True)

                def stage_epilogue(self, lines):
                    calls['epilogues'].append(list(lines))
                    return dict(ok=True)

            class StubProfile:
                def __init__(self, snap, path):
                    self._snap = snap
                    self.path = path

                def snapshot(self):
                    return self._snap

            marn_snap = dict(
                name='Marn',
                game_client_id='',
                background=False,
                introduced=True,
                sheet=dict(identity=dict(name='Marn', homeworld='Tatooine', occupation='bounty tracker')),
                quest=None,
            )
            pool = ThreadPoolExecutor(max_workers=1)
            try:
                class StubCtrl:
                    bridge = StubBridge()
                    profile = StubProfile(marn_snap, p2_dir / 'companion.json')
                    state = dict(mode='scripted')
                    talk = None
                    pending = None
                    epoch = 1
                    life_executor = pool

                    def _partner_name(self):
                        return 'Revan'

                    def _set(self, **kw):
                        pass

                    def _tell(self, msg):
                        calls['told'].append(msg)

                    def _memory(self):
                        raise RuntimeError('no sqlite in unit stub')

                ctrl = StubCtrl()
                ctx = dict(module='tat_m17ae', connected=True, actions_allowed=True, fighting=False, legends=[])

                # Boot quest_journal with no quest -> then adopt quest -> notify=True upsert!
                quest_journal.watch(ctrl, ctx, now=10.0)
                self.assertEqual(len(calls['journal']), 0)
                marn_snap['quest'] = dict(
                    about='an unpaid Hutt bounty',
                    title='Dust Ledger',
                    leads=[dict(id='L1', kind='world', planet='Tatooine', why='Check dock 3.', done=False)],
                    begun=10, last=10, ended=0, done=False, lapsed=False, changed='',
                )
                quest_journal.watch(ctrl, ctx, now=11.0)
                self.assertEqual(len(calls['journal']), 1)
                self.assertTrue(calls['journal'][0]['notify'])
                # Second tick with unchanged quest -> zero duplicate coopjournal calls
                quest_journal.watch(ctrl, ctx, now=12.0)
                self.assertEqual(len(calls['journal']), 1)

                # Cantina legend spawns Dessa in prerequisite-safe spacer tunic & blade in Anchorhead Cantina
                legends.watch(ctrl, ctx, now=12.0)
                self.assertEqual(len(calls['legends']), 1)
                self.assertEqual(calls['legends'][0]['name'], 'Dessa')
                self.assertEqual(calls['legends'][0]['armor_tpl'], 'g_a_clothes01')
                self.assertEqual(calls['legends'][0]['weapon_tpl'], 'g_w_vbroswrd01')

                # Clicking Dessa opens talk_open_with(777, ...) -> picking row 1 ('Accept datapad') creates keepsake!
                ctx_click = dict(ctx, legends=[dict(id=777, tag='p2legend_dessa', name='Dessa', talkRequests=1)])
                legends.watch(ctrl, ctx_click, now=13.0)
                self.assertIsNotNone(ctrl.talk)
                self.assertEqual(ctrl.talk['legend_id'], 777)

                ctrl.bridge._talk_state = dict(opened=1, running=False, node='said', option=1)
                legends.watch(ctrl, ctx_click, now=14.0)
                self.assertIsNone(ctrl.talk)
                self.assertEqual(len(calls['datapads']), 1)
                self.assertIn("Dessa's Road Note", calls['datapads'][0]['title'])

                # Entering Star Forge stages personalized credits epilogue
                epilogue.watch(ctrl, dict(ctx, module='sta_m45ad'), now=20.0)
                self.assertEqual(len(calls['epilogues']), 1)
                self.assertIn('KOTOR: UNSCRIPTED', calls['epilogues'][0][0])
            finally:
                pool.shutdown(wait=True)

            # 3. Launcher HTTP /api/gallery and /api/chronicle-card endpoints
            (p2_dir / 'companion.json').write_text(json.dumps(marn_snap), encoding='utf-8')
            lstate = launcher_app.LauncherState(root)
            srv = launcher_app.make_launcher_server(lstate, port=0)
            t_srv = None
            import threading
            t_srv = threading.Thread(target=srv.serve_forever, daemon=True)
            t_srv.start()
            try:
                base = f'http://127.0.0.1:{srv.server_port}'
                with urllib.request.urlopen(base + '/api/gallery', timeout=5) as r:
                    gal = json.loads(r.read().decode('utf-8'))
                self.assertEqual(len(gal['entries']), 2)  # Active Marn + Past Legend Dessa
                self.assertTrue(gal['entries'][0]['is_active'])
                self.assertEqual(gal['entries'][1]['name'], 'Dessa')

                with urllib.request.urlopen(base + '/api/chronicle-card?index=1&download=1', timeout=5) as r:
                    disp = r.headers.get('Content-Disposition') or ''
                    html_doc = r.read().decode('utf-8')
                self.assertIn('dessa-chronicle.html', disp)
                self.assertIn('Dessa', html_doc)
                self.assertIn('Jedi Consular', html_doc)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == '__main__':
    unittest.main()
