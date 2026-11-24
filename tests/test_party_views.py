"""Unit tests for Wave 1 F5 (party_views.py): earned impressions of canonical party members."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import sheet, temp_dir  # noqa: E402

from kotor_player2 import party_views  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import memory_briefing  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.record import Record  # noqa: E402
from kotor_player2.witness import Witness  # noqa: E402


class FakeBridge:
    host = None
    guest = None
    seats_seen = ['FriendGuest']


class FakeViewClient:
    def __init__(self, game_id):
        self.calls = []

    def form_party_view(self, profile, member_name, evidence, previous=''):
        self.calls.append((profile['name'], member_name, list(evidence), previous))
        return f"Doesn't trust a soul on Taris, though {member_name} holds the line when blasters come out."


class PartyViewsTests(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.record = Record(Path(self.temp.name) / 'record.sqlite')

    def tearDown(self):
        self.record.close()
        self.temp.cleanup()

    def test_due_member_requires_four_lines_or_two_fights_plus_two_lines(self):
        self.record.note_played(120)
        for i in range(3):
            self.record.append('conversation', f'Carth said: "Line {i}."', how='heard', people=['Carth'])
        self.assertIsNone(party_views.due_member(self.record, ['Carth'], now_played=120))

        self.record.append('conversation', 'Carth said: "Keep your eyes open down here."', how='heard', people=['Carth'])
        due = party_views.due_member(self.record, ['Carth'], now_played=120)
        self.assertIsNotNone(due)
        self.assertEqual(due['member'], 'Carth')
        self.assertEqual(len(due['evidence']), 4)

        # Fight + 2 lines path for Canderous
        self.record.append('conversation', 'Canderous said: "Davik pays me to break heads, not chat."',
                           how='heard', people=['Canderous'])
        self.record.append('conversation', 'Canderous said: "Point me at the Sith base."',
                           how='heard', people=['Canderous'])
        self.record.append('fight', 'Fought two Sith Troopers. All of them went down.',
                           how='saw', source=dict(party=['Kaela', 'Canderous']))
        self.assertIsNone(party_views.due_member(self.record, ['Canderous'], now_played=120))

        self.record.append('fight', 'Fought a Sith Heavy Trooper. All of them went down.',
                           how='saw', source=dict(party=['Kaela', 'Canderous']))
        due_cand = party_views.due_member(self.record, ['Canderous'], now_played=120)
        self.assertIsNotNone(due_cand)
        self.assertEqual(due_cand['member'], 'Canderous')
        self.assertEqual(len(due_cand['evidence']), 4)

    def test_cooldown_and_save_branch_isolation(self):
        self.record.note_played(300)
        for i in range(4):
            self.record.append('conversation', f'Bastila said: "Mind your focus ({i})."',
                               how='heard', people=['Bastila'])
        due = party_views.due_member(self.record, ['Bastila'], now_played=300)
        self.assertIsNotNone(due)
        self.record.append('opinion', party_views.record_entry('Dessa', 'Bastila', 'Sharp-tongued, carries too much pride.'),
                           how='concluded', people=['Bastila'], source=dict(party_view='Bastila', upto=due['upto']))

        # Even with 4 new lines right away, 30 play-minutes must pass before updating the same member's view.
        self.record.note_played(600)
        for i in range(4):
            self.record.append('conversation', f'Bastila said: "Stay alert ({i})."',
                               how='heard', people=['Bastila'])
        self.assertIsNone(party_views.due_member(self.record, ['Bastila'], now_played=600))

        due_later = party_views.due_member(self.record, ['Bastila'], now_played=300 + party_views.COOLDOWN_PLAYED + 5)
        self.assertIsNotNone(due_later)
        self.assertIn('Sharp-tongued', due_later['previous'])

        # Loading an earlier save at t=100 hides everything from t=300+.
        self.record.note_played(100)
        self.assertEqual(party_views.about_member(self.record, 'Bastila'), [])
        self.assertIsNone(party_views.due_member(self.record, ['Bastila'], now_played=100))

    def test_about_member_prioritizes_opinion_and_skips_arrival_roster_rows(self):
        self.record.note_played(100)
        self.record.append('party', 'Carth joined the party.', how='saw', people=['Carth'])
        self.record.append('conversation', 'Carth said: "We need off Taris."', how='heard', people=['Carth'])
        self.record.note_played(200)
        self.record.append('opinion', party_views.record_entry('Dessa', 'Carth', 'Steady shot, wound too tight.'),
                           how='concluded', people=['Carth'], source=dict(party_view='Carth', upto=2))
        for area in ('Upper City North', 'Upper City South', 'Lower City'):
            self.record.note_played(250)
            self.record.append('arrival', f'Arrived at Taris - {area}.', how='saw', people=['Kaela', 'Carth'])

        got = party_views.about_member(self.record, 'Carth', limit=2)
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0]['kind'], 'opinion')
        self.assertIn('Steady shot', got[0]['text'])
        self.assertEqual(got[1]['kind'], 'conversation')

    def test_controller_known_surfaces_party_view_and_guards_unmet_members(self):
        self.record.note_played(400)
        self.record.append('party', 'Trask joined the party.', how='saw', people=['Trask'])
        self.record.append('conversation', 'Carth said: "Sith patrols everywhere."', how='heard', people=['Carth'])
        self.record.append('opinion', party_views.record_entry('Dessa', 'Carth', 'Good under fire, bad at small talk.'),
                           how='concluded', people=['Carth'], source=dict(party_view='Carth', upto=2))

        ctx = dict(leader=dict(id=2, name='Kaela'), own=dict(id=1, name='Dessa'),
                   party_with_you=['Carth', 'Trask'], nearby=[])
        got = dict(Controller._known(None, self.record, ctx, named=['Jolee Bindo'], now=420))
        self.assertIn('Jolee Bindo', got)
        self.assertEqual(got['Jolee Bindo'], [])
        self.assertIn('Carth', got)
        self.assertTrue(any('you concluded this' in line for line in got['Carth']))
        self.assertNotIn('Trask', got)  # silent party member not named by the player stays out of prompt

        brief = memory_briefing(dict(recent=[], recalled=[], known=list(got.items())))
        self.assertIn('never bring in history, rank, homeworld or secrets', brief)
        self.assertIn('Never met, and nothing said of them in your hearing: Jolee Bindo.', brief)

    def test_controller_maybe_party_view_writes_opinion_and_excludes_seated_guest(self):
        root = Path(self.temp.name)
        store = ProfileStore(root / 'profile.json')
        store.configure({'game_client_id': '12345678-1234-4234-8234-123456789abc'})
        store.set_sheet(sheet('Dessa'))
        store.mark_introduced()
        clients = []

        def factory(gid):
            c = FakeViewClient(gid)
            clients.append(c)
            return c

        ctrl = Controller(root, store, bridge=FakeBridge(), client_factory=factory)
        ctrl.state['mode'] = 'player2'
        rec = ctrl._memory()
        rec.note_played(500)
        for i in range(4):
            rec.append('conversation', f'FriendGuest said: "Hi {i}."', how='heard', people=['FriendGuest'])
            rec.append('conversation', f'Carth said: "Watch that corner ({i})."', how='heard', people=['Carth'])

        ctx = dict(connected=True, module='tar_m02aa', leader=dict(id=2, name='Kaela'),
                   own=dict(id=1, name='Dessa'), party_with_you=['FriendGuest', 'Carth'])
        ctrl._maybe_party_view(ctx, 100.0)
        self.assertIsNotNone(ctrl.party_view_pending)
        deadline = time.monotonic() + 3.0
        while ctrl.party_view_pending and not ctrl.party_view_pending[0].done() and time.monotonic() < deadline:
            time.sleep(0.02)
        ctrl._maybe_party_view(ctx, 101.0)
        self.assertIsNone(ctrl.party_view_pending)
        self.assertEqual(len(clients), 1)
        self.assertEqual(clients[0].calls[0][1], 'Carth')  # FriendGuest excluded!
        opinions = [e for e in rec.about('Carth', limit=5) if e['kind'] == 'opinion']
        self.assertEqual(len(opinions), 1)
        self.assertEqual(opinions[0]['how'], 'concluded')
        self.assertEqual(opinions[0]['source'].get('party_view'), 'Carth')
        ctrl.close_memory()

    def test_witness_fight_entry_records_party_roster(self):
        w = Witness(self.record, 'Dessa')
        host_fight = dict(
            module='tar_m02aa', leader=2,
            party=[dict(id=2, name='Kaela', hp=20, maxhp=20, inCombat=True),
                   dict(id=9, name='Carth', hp=24, maxhp=24, inCombat=True)],
            nearby=[dict(id=50, name='Sith Trooper', type='creature', hostile=True, hp=10, maxhp=10, attackTarget=2)],
            combat=[dict(actions=[dict(attacker=50, target=2)])],
        )
        w.see(host_fight, dict(playedSeconds=60, areaName='Upper City'))
        host_after = dict(
            module='tar_m02aa', leader=2,
            party=[dict(id=2, name='Kaela', hp=20, maxhp=20, inCombat=False),
                   dict(id=9, name='Carth', hp=24, maxhp=24, inCombat=False)],
            nearby=[dict(id=50, name='Remains', type='creature', hostile=True, hp=0, maxhp=10, dead=True)],
            combat=[],
        )
        for s in range(4):
            w.see(host_after, dict(playedSeconds=61 + s, areaName='Upper City'))
        fights = self.record.select(kinds=('fight',), limit=2)
        self.assertEqual(len(fights), 1)
        self.assertEqual(fights[0]['source'].get('party'), ['Carth'])


if __name__ == '__main__':
    unittest.main()
