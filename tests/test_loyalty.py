"""Loyalty moments (approved idea 7): at high trust they may throw themselves at whoever is on their badly hurt partner;
at low trust they may hang back a moment as a fight begins; theirs to settle, carried out as a reflex (loyalty.py,
Controller._maybe_loyalty and _loyal_in_fight)."""
from concurrent.futures import Future
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from kotor_player2 import loyalty  # noqa: E402
from kotor_player2.budget import BACKGROUND  # noqa: E402
from kotor_player2.persona import briefing  # noqa: E402
from kotor_player2.profile import LOW_TRUST, TRUST_TO_TELL, ProfileStore  # noqa: E402
from test_character_sheet import sheet  # noqa: E402

LEADER = dict(id=7, name='Host', pos=[0.0, 0.0, 0.0], hp=10, maxhp=100)


class Rules(unittest.TestCase):
    def test_bands_of_trust(self):
        self.assertEqual(loyalty.band(TRUST_TO_TELL), 'high')
        self.assertEqual(loyalty.band(TRUST_TO_TELL - 1), 'middle')
        self.assertEqual(loyalty.band(LOW_TRUST), 'middle')
        self.assertEqual(loyalty.band(LOW_TRUST - 1), 'low')
        self.assertEqual(loyalty.band(None), 'middle')

    def test_who_is_on_the_partner_nearest_first_and_only_the_living(self):
        state = dict(nearby=[dict(id=1, name='Far thug', attackTarget=7, pos=[9.0, 0.0]),
                             dict(id=2, name='Near thug', attackTarget=7, pos=[1.0, 0.0]),
                             dict(id=3, name='Dead thug', attackTarget=7, pos=[0.5, 0.0], dead=True),
                             dict(id=4, name='On someone else', attackTarget=9, pos=[0.2, 0.0])])
        self.assertEqual([o['name'] for o in loyalty.on_partner(state, LEADER)], ['Near thug', 'Far thug'])
        self.assertEqual(loyalty.on_partner(state, {}), [])
        self.assertEqual(loyalty.on_partner(None, LEADER), [])

    def test_badly_hurt_is_alive_and_low(self):
        self.assertTrue(loyalty.badly_hurt(dict(hp=10, maxhp=100)))
        self.assertFalse(loyalty.badly_hurt(dict(hp=90, maxhp=100)))
        self.assertFalse(loyalty.badly_hurt(dict(hp=0, maxhp=100)))
        self.assertFalse(loyalty.badly_hurt(dict(hp=None, maxhp=100)))

    def test_the_question_and_the_answer(self):
        high = loyalty.stance_messages('WHO YOU ARE', 'high', 'Host', 70)[0]['content']
        self.assertIn('throw yourself at whoever it was', high)
        low = loyalty.stance_messages('WHO YOU ARE', 'low', 'Host', 10)[0]['content']
        self.assertIn('hang back a moment', low)
        self.assertIn('you do not leave them', low)                 # the owner's ruling: they never leave the party
        self.assertEqual(loyalty.check_stance(dict(yes=True, why='  Because.  ')), dict(yes=True, why='Because.'))
        for bad in (dict(yes='yes'), dict(why='x'), None):
            with self.assertRaises(ValueError):
                loyalty.check_stance(bad)
        self.assertIn('companion_loyalty', BACKGROUND)


def store_in(folder, trust):
    store = ProfileStore(Path(folder) / 'profile.json')
    store.set_sheet(sheet('Dessa'))
    store.mark_introduced()
    store.data['game_client_id'] = 'x'
    store.data['bond']['trust'] = trust
    return store


class Kept(unittest.TestCase):
    def test_a_stance_is_kept_and_read_before_every_reply_only_in_its_band(self):
        with tempfile.TemporaryDirectory() as folder:
            store = store_in(folder, 70)
            store.set_loyalty('high', True, 'They kept me alive on Taris.')
            self.assertIn('you throw yourself at whoever it is', briefing(store.snapshot()))
            self.assertIn('They kept me alive on Taris.', briefing(store.snapshot()))
            store.data['bond']['trust'] = 40                         # not that far any more
            self.assertNotIn('IN A FIGHT, BY HOW FAR', briefing(store.snapshot()))
            store.set_loyalty(None, None)
            self.assertIsNone(store.snapshot()['loyalty'])
            with self.assertRaises(ValueError):
                store.set_loyalty('middle', True)


class Record:
    def __init__(self):
        self.appended = []

    def append(self, kind, text, **more):
        self.appended.append((kind, text, more))


class Now:
    def submit(self, fn, *args, **kw):
        f = Future()
        try:
            f.set_result(fn(*args, **kw))
        except Exception as error:
            f.set_exception(error)
        return f


class Client:
    def __init__(self, yes=True):
        self.asked, self.yes = [], yes

    def loyalty_stance(self, profile, which, partner='', trust=0):
        self.asked.append((which, partner, trust))
        return dict(yes=self.yes, why='It is who I am.')


class Guest:
    def __init__(self):
        self.sent = []

    def cmd(self, command):
        self.sent.append(command)
        return dict(output=[])


class Bridge:
    def __init__(self):
        self.guest = Guest()
        self.last_host_state = dict(nearby=[dict(id=21, name='Vulkar thug', attackTarget=7, pos=[1.0, 0.0])])
        self.brain = []

    def auto_fight(self, on):
        self.brain.append(on)
        return True


class TheController(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def make(self, trust, yes=True, rolls=0.1):
        from kotor_player2.controller import Controller
        store = store_in(self.folder.name, trust)
        c = Controller.__new__(Controller)
        client = Client(yes)
        c.profile, c.client_factory, c.life_executor = store, (lambda key: client), Now()
        c.state = dict(mode='player2', context=dict(leader=dict(name='Host')))
        c.epoch, c.duel = 0, None
        c.loyalty_pending, c.loyalty_tried = None, float('-inf')
        c.loyal_fighting, c.hanging_until, c.guard_after = False, 0.0, 0.0
        c.fight_set, c.fight_pause = (5, True, 0), 0
        c.bridge = Bridge()
        record = Record()
        c._memory = lambda: record
        c.chance = lambda: rolls
        c.said = []
        c._set = lambda **kw: c.said.append(kw.get('last_action'))
        context = dict(connected=True, actions_allowed=True, module='tar_m03ae', fighting=False, leader=dict(LEADER, hp=90))
        return c, client, record, context

    def test_coming_into_a_band_they_settle_it_once_and_their_record_says_so(self):
        c, client, record, context = self.make(70)
        c._maybe_loyalty(context, 100.0)
        c._maybe_loyalty(context, 101.0)
        self.assertEqual(client.asked, [('high', 'Host', 70)])
        self.assertEqual(c.profile.snapshot()['loyalty']['band'], 'high')
        self.assertIn('throw themselves at whoever is on Host', record.appended[-1][1])
        c._maybe_loyalty(context, 102.0)
        self.assertEqual(len(client.asked), 1)

    def test_won_back_from_the_low_band_they_no_longer_hang_back(self):
        c, client, record, context = self.make(10)
        c._maybe_loyalty(context, 100.0)
        c._maybe_loyalty(context, 100.5)                            # the answer is taken at the next look
        self.assertEqual(c.profile.snapshot()['loyalty']['band'], 'low')
        c.profile.data['bond']['trust'] = 30
        c._maybe_loyalty(context, 101.0)
        self.assertIsNone(c.profile.snapshot()['loyalty'])
        self.assertIn('no longer hangs back', record.appended[-1][1])
        self.assertIn('earned back', record.appended[-1][1])

    def test_in_the_middle_nothing_is_asked(self):
        c, client, _, context = self.make(40)
        c._maybe_loyalty(context, 100.0)
        self.assertEqual(client.asked, [])

    def test_trusting_far_they_throw_themselves_at_whoever_is_on_their_badly_hurt_partner(self):
        c, _, record, context = self.make(70)
        c.profile.set_loyalty('high', True, 'Because.')
        context.update(fighting=True)
        c._loyal_in_fight(context, 100.0)                          # their partner is not badly hurt yet
        self.assertEqual(c.bridge.guest.sent, [])
        context['leader'] = dict(LEADER)
        c._loyal_in_fight(context, 101.0)
        self.assertEqual(c.bridge.guest.sent, ['coopattack 21'])
        self.assertEqual(c.bridge.brain, [False])                  # the game's own brain is off duty meanwhile
        self.assertIn('threw themselves at Vulkar thug', record.appended[-1][1])
        from kotor_player2.profile import debt
        self.assertIn('Vulkar thug, who was on you', debt(c.profile.snapshot()['bond'])['by_partner'][-1])   # their partner owes them
        c._loyal_in_fight(context, 102.0)                           # not again at once
        self.assertEqual(len(c.bridge.guest.sent), 1)
        c._loyal_in_fight(context, 101.0 + loyalty.GUARD_AGAIN)
        self.assertEqual(len(c.bridge.guest.sent), 2)

    def test_one_who_would_not_does_not(self):
        c, _, _, context = self.make(70)
        c.profile.set_loyalty('high', False, 'Not for anyone.')
        context.update(fighting=True, leader=dict(LEADER))
        c._loyal_in_fight(context, 100.0)
        self.assertEqual(c.bridge.guest.sent, [])

    def test_trusting_little_they_hang_back_a_moment_as_a_fight_begins_then_join_it(self):
        c, _, record, context = self.make(10)
        c.profile.set_loyalty('low', True, 'Not my fight yet.')
        c._loyal_in_fight(context, 100.0)
        context['fighting'] = True
        c._loyal_in_fight(context, 101.0)                           # it begins
        self.assertIn('hung back a moment', record.appended[-1][1])
        self.assertEqual(c.bridge.guest.sent, ['coopcancel'])
        c._loyal_in_fight(context, 103.0)                           # still held: the game would send them in
        self.assertEqual(c.bridge.guest.sent, ['coopcancel', 'coopcancel'])
        c._loyal_in_fight(context, 101.0 + loyalty.HANG_BACK)       # then they join it
        self.assertEqual(len(c.bridge.guest.sent), 2)
        self.assertEqual(len(record.appended), 1)                   # one fight, one hanging back

    def test_a_roll_lets_some_fights_be_joined_at_once_and_a_duel_is_never_hung_back_from(self):
        c, _, record, context = self.make(10, rolls=0.9)
        c.profile.set_loyalty('low', True, 'Not my fight yet.')
        context['fighting'] = True
        c._loyal_in_fight(context, 100.0)
        self.assertEqual((record.appended, c.bridge.guest.sent), ([], []))
        c, _, record, context = self.make(10)
        c.profile.set_loyalty('low', True, 'Not my fight yet.')
        c.duel = dict(a=1)
        context['fighting'] = True
        c._loyal_in_fight(context, 100.0)
        self.assertEqual(record.appended, [])


if __name__ == '__main__':
    unittest.main()
