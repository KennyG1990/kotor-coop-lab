"""Unit tests for Wave 1 F3 (trade.py): personal-purse merchant selling & buying."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402

from kotor_player2 import focus, trade  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.player2 import Player2Client, decision_with_inner  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.record import Record  # noqa: E402


class FakeGuestChannel:
    def __init__(self):
        self.spoken = []

    def cmd(self, line):
        self.spoken.append(line)
        return dict(ok=True, output=[])


class FakeTradeBridge:
    host = True

    def __init__(self):
        self.guest = FakeGuestChannel()
        self.store_opening = None
        self.credits = 50
        self.offered = 0
        self.sold = []
        self.bought = []
        self.closed = 0
        self._phase = 'offer'

    def accept_store_offer(self):
        self.offered += 1
        self._phase = 'open'
        return True

    def store_state(self):
        if self._phase == 'offer':
            return dict(open=False, credits=self.credits, stock=[], offer=dict(kind=1, target=77, name='Kebla Yurt'))
        return dict(
            open=True, credits=self.credits,
            stock=['g_i_medeqpmnt01@40', 'g_i_adrnaline002@35', 'g_i_mysteryraw@90'],
            offer=dict(kind=0),
        )

    def gear(self):
        return dict(
            slots=[dict(slot=4, name='Main hand', item=dict(tpl='g_w_blstrpstl005', name="Bendak's Blaster"))],
            bag=[
                dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', stack=1),
                dict(tpl='g_i_medeqpmnt01', name='Medpac', use='heal', stack=2),
            ],
        )

    def store_sell(self, tpl):
        self.sold.append(tpl)
        self.credits += 25
        return True

    def store_buy(self, tpl):
        self.bought.append(tpl)
        self.credits -= 40
        return True

    def store_close(self):
        self.closed += 1
        return True


class FakeTradeClient:
    def __init__(self, game_id):
        self.seen_stock = None
        self.seen_sellable = None

    def choose_trade(self, profile, credits, stock, sellable, *, asked='', recent=(), own=None):
        self.seen_stock = list(stock)
        self.seen_sellable = list(sellable)
        # Sell spare Blaster Pistol (s1 -> +25 cr -> 75 cr), then buy Medpac (b1 -> -40 cr -> 35 cr)
        msgs, sell_map, buy_map = trade.trade_messages('WHO', '', credits, stock, sellable, asked=asked)
        raw = dict(sell=['s1'], buy=['b1'], shortfall_item=None, why='Sold my spare blaster and picked up a medpac.')
        return trade.resolve_picks(raw, sell_map, buy_map, credits)


class TradeTests(unittest.TestCase):
    def test_protected_items_are_never_offered_as_sellable(self):
        temp = temp_dir()
        try:
            rec = Record(Path(temp.name) / 'rec.sqlite')
            rec.note_played(1000)
            rec.append('noted', 'The player handed Dessa Vibroblade.', how='saw')
            profile = dict(name='Dessa', discipline=dict(arms='pistol'))
            # Empty main hand: best discipline weapon in bag (g_w_blstrpstl006 Heavy Blaster) must be protected,
            # while weaker spare g_w_blstrpstl001 IS sellable!
            gear = dict(
                slots=[],
                bag=[
                    dict(tpl='g_w_blstrpstl006', name='Heavy Blaster', stack=1),       # best pistol -> protected!
                    dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', stack=1),      # weaker spare -> sellable!
                    dict(tpl='g_w_vbroshort01', name='Vibroblade', stack=1),           # gifted <30m -> protected!
                    dict(tpl='g_i_medeqpmnt01', name='Medpac', use='heal', stack=4),   # <5 medpacs -> protected!
                    dict(tpl='g_i_drdrepeqp001', name='Repair Kit', stack=6),          # 6 kits -> only 2 sellable!
                    dict(tpl='g_i_plotpass01', name='Sith Passcard', plot=True, stack=1),  # plot -> protected!
                    dict(tpl='g_i_rawcode01', name='g_i_rawcode01', stack=1),          # raw resref -> stripped!
                ],
            )
            got = trade.sellable_items(gear, profile, record=rec, now_played=1200)
            by_tpl = {x['tpl']: x for x in got}
            self.assertEqual(set(by_tpl), {'g_w_blstrpstl001', 'g_i_drdrepeqp001'})
            self.assertEqual(by_tpl['g_i_drdrepeqp001']['count'], 2)

            # Once >30 play-minutes pass, the gifted Vibroblade is no longer gift-locked.
            got_later = trade.sellable_items(gear, profile, record=rec, now_played=1000 + trade.GIFT_PROTECT_SECONDS + 10)
            self.assertIn('g_w_vbroshort01', {x['tpl'] for x in got_later})
            rec.close()
        finally:
            temp.cleanup()

    def test_stock_items_and_trade_messages_strip_all_raw_resrefs_and_enforce_budget(self):
        st = dict(open=True, credits=50, stock=['g_i_medeqpmnt01@40', 'g_i_belt009@120', 'g_i_unknownraw99@10'])
        stock = trade.stock_items(st)
        self.assertEqual([(x['tpl'], x['name'], x['price']) for x in stock], [
            ('g_i_medeqpmnt01', 'Medpac', 40),
            ('g_i_belt009', 'Stealth Field Generator', 120),
        ])
        sellable = [dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', count=1, price=25)]
        msgs, sell_map, buy_map = trade.trade_messages('WHO YOU ARE', '', 50, stock, sellable)
        prompt_text = msgs[0]['content'] + '\n' + msgs[1]['content']
        self.assertNotIn('g_i_medeqpmnt01', prompt_text)
        self.assertNotIn('g_w_blstrpstl001', prompt_text)
        self.assertNotIn('g_i_unknownraw99', prompt_text)

        # With 50 credits and 0 sells, trying to buy b2 (120 cr) + b1 (40 cr) drops b2 and keeps b1 (40 <= 50)!
        plan = trade.resolve_picks(
            dict(sell=[], buy=['b2', 'b1'], shortfall_item='Stealth Field Generator', why='Short on credits for the belt.'),
            sell_map, buy_map, credits=50)
        self.assertEqual([b['tpl'] for b in plan['buys']], ['g_i_medeqpmnt01'])
        self.assertEqual(plan['shortfall_item'], 'Stealth Field Generator')

    def test_shop_intent_is_player_initiated_only_and_zero_bloat_on_unrelated_turns(self):
        dec = decision_with_inner(dict(
            reply='I will check what Kebla Yurt has on the shelf.',
            intent=dict(kind='shop', target_id=77, skill=None),
            then=[], build=None, remember=[],
        ))
        self.assertEqual(dec['intent'], dict(kind='shop', target_id=77, skill=None))

        profile = dict(name='Dessa', sheet=sheet('Dessa'), history=[], memories=[], actual_build=None,
                       build=dict(class_name='scout', gender='female', skill_priority=['repair']),
                       thoughts=False, bond=dict(trust=40, regard=50))
        client = Player2Client(GAME_ID)
        unrelated_ctx = dict(connected=True, actions_allowed=True, nearby=[], _focus={'party'})
        sys_unrelated = client._decision_request(profile, 'Did you hear Carth?', unrelated_ctx)[0][0]['content']
        self.assertNotIn('- shop: ONLY when your partner asks', sys_unrelated)

    def test_watch_accepts_offer_sells_spare_buys_medpac_and_records_exact_credits(self):
        temp = temp_dir()
        try:
            root = Path(temp.name)
            store = ProfileStore(root / 'profile.json')
            store.configure({'game_client_id': GAME_ID})
            store.set_sheet(sheet('Dessa'))
            store.set_discipline(dict(arms='pistol', why='Sidearm.', chosen_by='companion'))
            store.mark_introduced()
            bridge = FakeTradeBridge()
            clients = []

            def factory(gid):
                c = FakeTradeClient(gid)
                clients.append(c)
                return c

            ctrl = Controller(root, store, bridge=bridge, client_factory=factory)
            ctrl.state['mode'] = 'player2'
            ctx = dict(connected=True, actions_allowed=True, fighting=False, module='tar_m02ae',
                       own=dict(id=1, name='Dessa', pos=[0.0, 0.0, 0.0]),
                       leader=dict(id=2, name='Kaela', pos=[1.0, 0.0, 0.0]),
                       nearby=[dict(id=77, name='Kebla Yurt', type='creature', pos=[1.5, 0.0, 0.0], dist=1.5)])
            ctrl.state['context'] = ctx

            # Without store_opening (player never asked), watch() does nothing even when beside a merchant!
            trade.watch(ctrl, ctx, 5.0)
            self.assertIsNone(ctrl.trade_session)
            self.assertEqual(bridge.offered, 0)

            # Player asks -> store_opening set -> offer accepted -> choose_trade -> coopsell -> coopbuy -> close
            bridge.store_opening = dict(target_id=77, name='Kebla Yurt', since=10.0, far=1.5, asked='Sell your spare pistol and buy a medpac.')
            trade.watch(ctrl, ctx, 10.5)   # accepts offer (coopoffer 1)
            self.assertEqual(bridge.offered, 1)
            trade.watch(ctrl, ctx, 11.0)   # store now open -> submits choose_trade
            self.assertEqual(ctrl.trade_session['phase'], 'choosing')
            deadline = time.monotonic() + 3.0
            while not ctrl.trade_session['future'].done() and time.monotonic() < deadline:
                time.sleep(0.02)
            trade.watch(ctrl, ctx, 11.5)
            self.assertIsNone(ctrl.trade_session)
            self.assertEqual(bridge.sold, ['g_w_blstrpstl001'])
            self.assertEqual(bridge.bought, ['g_i_medeqpmnt01'])
            self.assertEqual(bridge.credits, 35)
            self.assertEqual(bridge.closed, 1)

            notes = [e['text'] for e in ctrl._memory().select(kinds=('noted',), newest_first=False)]
            self.assertTrue(any('Dessa sold Blaster Pistol and bought Medpac (35 credits left, -15).' in n for n in notes))
            ctrl.close_memory()
        finally:
            temp.cleanup()


if __name__ == '__main__':
    unittest.main()
