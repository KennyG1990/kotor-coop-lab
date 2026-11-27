"""Talking through the game's own conversation screen: options with the game's tags and checks, and the
turns of a conversation in the running companion."""
import base64
import copy
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID, Bridge as PlainBridge, sheet, temp_dir  # noqa: E402

from kotor_player2 import talk  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import memory_briefing  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error, decision_schema  # noqa: E402
from kotor_player2.profile import FORCED_MIND_STEP, ProfileStore  # noqa: E402

OPTIONS = [
    dict(label='Ask about her past', line='You never talk about where you came from. What happened before the ship?', attempt='none', hard='easy'),
    dict(label='Come to the lower city', line='I need you down there with me. Trust me on this.', attempt='persuade', hard='medium'),
    dict(label='You will give me the datapad', line='You want to give me the datapad.', attempt='force_persuade', hard='hard'),
    dict(label='The captain ordered it', line='The captain told me to take it before he died.', attempt='lie', hard='easy'),
]


class OptionsForTheScreen(unittest.TestCase):
    def test_an_exchange_carries_the_games_tags_and_the_games_own_checks(self):
        spec, rows = talk.exchange('I have not forgotten the wreck.', OPTIONS, 'player')
        self.assertEqual((spec['line'], spec['playerTag']), ('I have not forgotten the wreck.', 'player'))
        shown = spec['options']
        self.assertEqual(shown[0], dict(label='Ask about her past', line=OPTIONS[0]['line']))
        self.assertEqual((shown[1]['label'], shown[1]['check']), ('[Persuade] Come to the lower city', 'k_con_persmed'))
        self.assertNotIn('showIf', shown[1])
        # Offered only to one who has the power, and the hardest only to one with Dominate Mind: the game's rule.
        self.assertEqual((shown[2]['label'], shown[2]['showIf']), ('[Force Persuade] You will give me the datapad', 'k_con_fpershigh'))
        self.assertNotIn('check', shown[2])
        # The game has no skill of its own for a lie: its [Lie] replies use Persuade.
        self.assertEqual((shown[3]['label'], shown[3]['check']), ('[Lie] The captain ordered it', 'k_con_perseasy'))
        self.assertEqual(shown[4], dict(label='[Say something else]', line='', end=True))
        self.assertEqual(shown[5], dict(label="That's all for now.", line="That's all for now.", end=True))
        self.assertNotIn('[How we work together]', [o['label'] for o in shown])
        self.assertEqual([r['kind'] for r in rows], ['option', 'option', 'option', 'option', 'type', 'leave'])

    def test_their_line_is_given_time_to_be_read_and_a_slower_mouth(self):
        short, _ = talk.exchange('No.', OPTIONS, 'player')
        long, _ = talk.exchange('x' * 300, OPTIONS, 'player')
        endless, _ = talk.exchange('x' * 5000, OPTIONS, 'player')
        self.assertEqual((short['read'], long['read'], endless['read']), (talk.READ_LEAST, 29, talk.READ_MOST))
        self.assertGreater(long['read'], 14)                        # the engine's own most, which cut long replies short
        self.assertEqual((short['mouth'], talk.MOUTH_SPEED), (0.35, 0.35))

    def test_every_tier_maps_to_one_of_the_games_five_scripts(self):
        self.assertEqual(talk.PERSUADE_CHECK, dict(easy='k_con_perseasy', medium='k_con_persmed', hard='k_con_pershigh'))
        self.assertEqual(talk.FORCE_GATE, dict(easy='k_con_fperslow', medium='k_con_fperslow', hard='k_con_fpershigh'))

    def test_it_travels_as_one_word(self):
        spec, _ = talk.exchange('Héllo there.', OPTIONS[:1])
        word = talk.encode(spec)
        self.assertNotIn(' ', word)
        self.assertEqual(json.loads(base64.b64decode(word).decode('utf-8')), spec)

    def test_what_the_player_did_is_read_from_the_engines_state(self):
        _, rows = talk.exchange('x', OPTIONS)
        still = dict(running=True, node='line', option=-1, checked=False, passed=False)
        self.assertIsNone(talk.outcome(still, rows))
        plain = talk.outcome(dict(node='said', option=0, checked=False, passed=False), rows)
        self.assertEqual((plain['kind'], plain['option']['label'], plain['passed']), ('option', 'Ask about her past', None))
        won = talk.outcome(dict(node='waiting', option=1, checked=True, passed=True), rows)
        lost = talk.outcome(dict(node='said', option=1, checked=True, passed=False), rows)
        self.assertEqual((won['passed'], lost['passed']), (True, False))
        self.assertTrue(talk.outcome(dict(node='said', option=2, checked=False, passed=False), rows)['passed'])   # could be chosen: it worked
        self.assertEqual(talk.outcome(dict(node='said', option=4), rows)['kind'], 'type')
        self.assertEqual(talk.outcome(dict(node='said', option=5), rows)['kind'], 'leave')
        self.assertIsNone(talk.outcome(dict(node='said', option=9), rows))

    def test_the_reply_is_told_how_the_game_ruled_never_left_to_decide_it(self):
        self.assertEqual(talk.attempt_note(OPTIONS[0], None), '')
        self.assertIn('it worked on you this time', talk.attempt_note(OPTIONS[1], True))
        self.assertIn('it did not work on you', talk.attempt_note(OPTIONS[1], False))
        self.assertIn('something that is not true', talk.attempt_note(OPTIONS[3], True))
        self.assertIn('with the Force, and it took hold', talk.attempt_note(OPTIONS[2], True))

    def test_malformed_options_are_dropped_and_a_models_own_tag_is_removed(self):
        got = talk.fit_options([dict(label='[Persuade] Come with me', line='Come.', attempt='persuade', hard='hard'),
                                dict(label='Come with me', line='Again.', attempt='none', hard='easy'),     # the same label twice
                                dict(label='', line='x', attempt='none', hard='easy'), 'nonsense', dict(label='No line'),
                                dict(label='Odd', line='Fine.', attempt='seduce', hard='impossible')] + OPTIONS)
        self.assertEqual(got[0], dict(label='Come with me', line='Come.', attempt='persuade', hard='hard'))
        self.assertEqual(got[1], dict(label='Odd', line='Fine.', attempt='none', hard='easy'))
        self.assertEqual(len(got), 4)
        self.assertEqual(talk.fit_options(None), [])

    def test_a_long_reply_is_cut_at_a_sentence_for_the_screen(self):
        long = ' '.join(['This is a sentence about the journey.'] * 30)
        cut = talk.screen_line(long)
        self.assertLessEqual(len(cut.encode('utf-8')), 600)
        self.assertTrue(cut.endswith('.'))
        self.assertEqual(talk.screen_line('Short.'), 'Short.')


class AskingForOptions(unittest.TestCase):
    def reply(self, options):
        import io
        answer = dict(reply='I have not forgotten.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])
        if options is not None:
            answer['options'] = options
        class Line:
            def open(line, request, timeout):
                line.payload = json.loads(request.data)
                return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(answer)))])).encode())
        line = Line()
        profile = dict(name='Dessa', personality='A field medic.', sheet=sheet(), history=[], memories=[],
                       build=dict(class_name='scout', gender='female', skill_priority=[]), actual_build=None)
        return Player2Client(GAME_ID, opener=line), line, profile

    def test_with_the_screen_open_the_reply_comes_with_options(self):
        client, line, profile = self.reply(copy.deepcopy(OPTIONS))
        got = client.decide(profile, 'Hello.', {}, talk=True)
        self.assertEqual([o['label'] for o in got['options']], [o['label'] for o in OPTIONS])
        self.assertEqual(got['reply'], 'I have not forgotten.')
        system = line.payload['messages'][0]['content']
        self.assertIn('OPTIONS. Besides your reply', system)
        self.assertIn("They are your partner's words, not yours", system)
        self.assertIn('"options"', system)                       # the plain-words note names the field
        self.assertEqual(line.payload['response_format'], dict(type='json_object'))
        self.assertIn('"options"', line.payload['messages'][0]['content'].split('Answer with one JSON object')[1])

    def test_without_the_screen_nothing_about_options_is_asked(self):
        client, line, profile = self.reply(None)
        got = client.decide(profile, 'Hello.', {})
        self.assertNotIn('options', got)
        self.assertNotIn('OPTIONS.', line.payload['messages'][0]['content'])
        self.assertNotIn('"options"', line.payload['messages'][0]['content'].split('Answer with one JSON object')[1])
        for field in decision_schema(False)['required']:   # the shape a player starts with: no thought in words
            self.assertIn('"' + field + '"', line.payload['messages'][0]['content'])

    def test_a_bad_option_list_never_costs_the_reply(self):
        client, _, profile = self.reply('three good ideas')
        got = client.decide(profile, 'Hello.', {}, talk=True)
        self.assertEqual((got['reply'], got['options']), ('I have not forgotten.', []))


class Bridge(PlainBridge):
    """A connected companion whose host has the conversation screen."""
    def __init__(self):
        super().__init__()
        self.clicks, self.opened, self.state, self.closed, self.refuse = 0, [], dict(running=False, node='none', option=-1, opened=0), 0, ''
        self.turned = []     # the screens that held while they thought, kept apart from what they said

    def talk_mark(self, on=True):
        self.marked = on
        return True

    def talk_requests(self):
        return self.clicks

    def player_stats(self):
        return dict(tag='player', persuade=4, level=3, affectMind=False, dominateMind=False)

    def talk_open(self, word):
        if self.refuse:
            raise ValueError(self.refuse)
        spec = json.loads(base64.b64decode(word).decode('utf-8'))
        if spec['line'].endswith(' turns to you.)'):
            self.turned.append(spec)
            self.state = dict(running=True, node='line', option=-1, checked=False, passed=False, opened=-len(self.turned))
            return dict(self.state)
        self.opened.append(spec)
        self.state = dict(running=True, node='line', option=-1, checked=False, passed=False, opened=len(self.opened))
        return dict(self.state)

    def talk_state(self):
        return dict(self.state)

    def talk_close(self):
        self.closed += 1
        self.state = dict(self.state, running=False)

    def pick(self, row, **extra):
        self.state = dict(self.state, node='said', option=row, **extra)


class Mind:
    calls, fail = [], None

    def __init__(self, game_id):
        pass

    def embed(self, texts):
        return [[1.0] + [0.0] * 255 for _ in texts]

    def decide(self, profile, message, context, memory=None, talk=False):
        Mind.calls.append(dict(message=message, memory=copy.deepcopy(memory), talk=talk))
        Mind.gate.wait(5)                                           # held shut by a test while they are still thinking
        if Mind.fail:
            raise Mind.fail
        decision = dict(reply='Reply %d.' % len(Mind.calls), intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])
        if talk:
            decision['options'] = copy.deepcopy(OPTIONS)
        return decision


Mind.gate = __import__('threading').Event()
Mind.gate.set()


class AConversationOnTheGamesScreen(unittest.TestCase):
    def setUp(self):
        Mind.calls, Mind.fail = [], None
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
        self.profile.set_sheet(sheet())
        __import__('test_character_sheet').past_first_hour(self.profile)
        self.profile.mark_introduced()
        self.bridge = Bridge()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Mind)
        self.controller._set(mode='player2')

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.health_executor, self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def look(self, times=1):
        for _ in range(times):
            self.controller.last_observe = 0
            deadline = time.monotonic() + 5
            while True:
                try:  # as the companion's own loop does: a fault is reported, the loop goes on
                    self.controller.tick()
                except Player2Error:
                    pass
                if not self.controller.pending or time.monotonic() > deadline:
                    break
                time.sleep(0.01)

    def spoken_in_chat(self):
        return [c for c in self.bridge.guest.commands if c.startswith('coopsay ')]

    def remembered(self):
        return [e['text'] for e in self.controller.record.select(newest_first=False)] if self.controller.record else []

    def open(self):
        self.look()                 # the seat is marked as one that can be talked to
        self.bridge.clicks += 1     # the player clicks the companion
        self.look()

    def test_clicking_them_opens_the_screen_with_their_line_and_generated_options(self):
        self.look()
        self.assertTrue(self.bridge.marked)
        self.assertEqual(self.bridge.opened, [])
        self.bridge.clicks += 1
        self.look()
        self.assertEqual(len(self.bridge.opened), 1)
        shown = self.bridge.opened[0]
        self.assertEqual((shown['line'], shown['playerTag']), ('Reply 1.', 'player'))
        self.assertEqual(shown['options'][0]['label'], 'Ask about her past')
        self.assertEqual(shown['options'][1]['check'], 'k_con_persmed')
        self.assertTrue(talk.is_turn_to_talk(Mind.calls[0]['message']))
        self.assertTrue(Mind.calls[0]['talk'])
        self.assertEqual(self.spoken_in_chat(), [])                 # on the screen, not also in the chat

    def test_the_screen_is_theirs_from_the_click_before_their_answer_has_come(self):
        Mind.gate.clear()                                           # they are still thinking
        try:
            self.look()
            self.bridge.clicks += 1
            self.controller.last_observe = 0
            self.controller.tick()
            self.assertEqual(self.bridge.turned, [dict(line='(Dessa turns to you.)', playerTag='player', hold=120, read=1, mouth=0.1,
                                                       options=[dict(label='Never mind.', line='Never mind.', end=True)])])
            self.assertEqual(self.bridge.opened, [])
        finally:
            Mind.gate.set()
        self.look()
        self.assertEqual(len(self.bridge.opened), 1)                # and their answer takes it over

    def test_leaving_that_screen_before_they_answer_sends_the_answer_to_the_chat(self):
        Mind.gate.clear()
        try:
            self.look()
            self.bridge.clicks += 1
            self.controller.last_observe = 0
            self.controller.tick()
            self.bridge.pick(0)                                     # Never mind.
            self.controller.last_observe = 0
            self.controller.tick()
            self.assertIsNone(self.controller.talk)
        finally:
            Mind.gate.set()
        self.look()
        self.assertEqual(self.bridge.opened, [])
        self.assertEqual(self.spoken_in_chat(), ['coopsay Reply 1.'])

    def test_a_click_while_a_menu_is_up_is_answered_when_they_are_free_and_not_lost(self):
        self.look()
        seen = self.bridge.observe
        self.bridge.observe = lambda: dict(seen(), actions_allowed=False)
        self.bridge.clicks += 1
        self.look()
        self.assertEqual(self.bridge.opened, [])
        self.bridge.observe = seen
        self.look()
        self.assertEqual(len(self.bridge.opened), 1)                # seen in a hidden game: the click had been lost

    def test_a_click_they_could_not_answer_for_too_long_is_no_longer_wanted(self):
        self.look()
        seen = self.bridge.observe
        self.bridge.observe = lambda: dict(seen(), actions_allowed=False)
        self.bridge.clicks += 1
        self.look()
        self.controller.talk_wanted -= 60
        self.look()
        self.bridge.observe = seen
        self.look()
        self.assertEqual(self.bridge.opened, [])

    def test_a_picked_option_is_said_in_full_and_answered_on_the_screen(self):
        self.open()
        self.bridge.pick(0)
        self.look()
        self.assertEqual(Mind.calls[1]['message'], OPTIONS[0]['line'])          # the real line, not the label
        self.assertNotIn('talk', Mind.calls[1]['memory'])                       # ordinary talk: nothing to rule on
        self.assertEqual(len(self.bridge.opened), 2)
        self.assertEqual(self.bridge.opened[1]['line'], 'Reply 2.')
        self.assertTrue(any(OPTIONS[0]['line'] in t for t in self.remembered()))

    def test_a_persuasion_is_ruled_by_the_game_and_the_reply_is_told_the_ruling(self):
        self.open()
        self.bridge.pick(1, checked=True, passed=False)
        self.look()
        self.assertIn('it did not work on you', Mind.calls[1]['memory']['talk'])
        self.assertTrue(any('tried to persuade Dessa' in t and 'It did not work.' in t for t in self.remembered()))
        self.bridge.pick(1, checked=True, passed=True)
        self.look()
        self.assertIn('it worked on you this time', Mind.calls[2]['memory']['talk'])

    def test_force_persuade_that_could_be_chosen_has_worked_and_is_remembered(self):
        self.open()
        self.bridge.pick(2)
        self.look()
        self.assertIn('with the Force, and it took hold', Mind.calls[1]['memory']['talk'])
        self.assertTrue(any("used the Force on Dessa's mind" in t for t in self.remembered()))

    def test_bending_their_mind_costs_ten_of_their_trust_and_changes_nothing_they_believe(self):
        before = self.profile.snapshot()
        self.open()
        self.bridge.pick(2)
        self.look()
        after = self.profile.snapshot()
        self.assertEqual(FORCED_MIND_STEP, 10)
        self.assertEqual(after['bond']['trust'], before['bond']['trust'] - 10)
        self.assertEqual(after['bond']['regard'], before['bond']['regard'])
        self.assertEqual(after['bond']['moves'][-1]['cause'],
                         'They bent your mind with the Force to get their way: "You want to give me the datapad."')
        self.assertEqual(after['sheet']['convictions'], before['sheet']['convictions'])     # no belief is rewritten
        self.assertEqual(after['alignment'], before['alignment'])

    def test_an_ordinary_persuasion_costs_no_trust_whether_it_works_or_not(self):
        before = self.profile.snapshot()['bond']
        self.open()
        self.bridge.pick(1, checked=True, passed=True)
        self.look()
        self.bridge.pick(1, checked=True, passed=False)
        self.look()
        self.assertEqual(self.profile.snapshot()['bond'], before)

    def test_conversation_has_no_meta_settings_and_companion_settings_apply_through_mod_settings(self):
        self.open()
        shown = self.bridge.opened[-1]
        self.assertFalse(any('How we work together' in o['label'] for o in shown['options']))
        self.assertFalse(any(r['kind'] in ('settings', 'set') for r in self.controller.talk['rows']))
        # Changing how they work together through Mod Settings (`apply_companion_setting` / `SettingsPage`)
        # updates their profile and records conduct changes in their memory with no LLM call.
        self.assertTrue(self.controller.apply_companion_setting('equipment', 'player', dict(leader=dict(name='Revan'), module='end_m01aa')))
        self.assertEqual(self.profile.snapshot()['equipment'], 'player')
        self.assertIn('Revan decided to choose what Dessa wears from now on.', ' '.join(self.remembered()))
        self.assertTrue(self.controller.apply_companion_setting('fights', False, dict(leader=dict(name='Revan'), module='end_m01aa')))
        self.assertIs(self.profile.snapshot()['fights'], False)
        self.assertIn('Revan asked Dessa to hold back in a fight', ' '.join(self.remembered()))
        self.assertTrue(self.controller.apply_companion_setting('thoughts', False))
        self.assertFalse(self.profile.snapshot()['thoughts'])
        self.assertTrue(self.controller.apply_companion_setting('joules_cap', 25))
        self.assertEqual(self.profile.snapshot()['joules_cap'], 25)
        self.assertFalse(self.controller.apply_companion_setting('joules_cap', 999))
        self.assertEqual(self.profile.snapshot()['joules_cap'], 25)
        self.assertEqual(len(Mind.calls), 1)

    def test_back_returns_to_what_they_last_said_and_its_options(self):
        bag = [dict(tpl='g_i_medeqpmnt01', name='Medpac', stack=1)]
        self.bridge.host_items = lambda: list(bag)
        self.controller._set(host_items=list(bag))
        self.open()
        first = self.bridge.opened[0]
        self.assertEqual(first['options'][5]['label'], talk.GIVE)
        self.bridge.pick(5)                                         # [Give them something]
        self.look()
        self.assertEqual(self.bridge.opened[-1]['line'], '(What do you hand Dessa?)')
        self.bridge.pick(1)                                         # Back to talking.
        self.look()
        self.assertEqual((self.bridge.opened[-1]['line'], self.bridge.opened[-1]['options']), (first['line'], first['options']))
        self.assertEqual(len(Mind.calls), 1)
        self.bridge.pick(6)                                         # and leaving still leaves
        self.look()
        self.assertIsNone(self.controller.talk)

    def test_empty_bag_hides_give_and_safe_hub_overflow_preserves_dialogue_and_all_actions(self):
        # Empty bag -> [Give them something] is NOT offered
        self.bridge.host_items = lambda: []
        self.controller._set(host_items=[])
        self.open()
        labels0 = [o['label'] for o in self.bridge.opened[-1]['options']]
        self.assertNotIn(talk.GIVE, labels0)
        self.bridge.pick(5)
        self.look(2)

        # Safe hub with 5 utility actions -> >= 3 dialogue replies stay inline, rest sit under [More actions together]
        extras = [
            (dict(label='[Ask about reflexes]', line='Tell me about those reflexes.'), dict(kind='jedi_probe')),
            (dict(label='[Use the workbench]', line='Check the workbench.', end=True), dict(kind='bench', target_id=11)),
            (dict(label='[Part ways here]', line='Let us part ways.'), dict(kind='retire_ask')),
            (dict(label='[Challenge them to a sparring bout]', line='Care to spar?'), dict(kind='bout_menu')),
        ]
        spec, rows = talk.exchange('Quiet aboard the ship.', OPTIONS, 'player', give=True, journal=True, extra=extras)
        self.assertEqual(len(spec['options']), talk.ROWS)
        self.assertEqual([r['kind'] for r in rows[:2]], ['option', 'option'])
        self.assertEqual(rows[-2]['kind'], 'more_actions')
        sub_spec, sub_rows = talk.actions_exchange('Dessa', rows[-2]['utilities'], page=0)
        self.assertLessEqual(len(sub_spec['options']), talk.ROWS)
        sub_spec2, sub_rows2 = talk.actions_exchange('Dessa', rows[-2]['utilities'], page=1)
        self.assertLessEqual(len(sub_spec2['options']), talk.ROWS)
        offered_kinds = {r['kind'] for r in rows + sub_rows + sub_rows2}
        self.assertTrue({'give', 'journal', 'jedi_probe', 'bench', 'retire_ask', 'bout_menu'}.issubset(offered_kinds))

    def test_chat_lines_are_asked_to_stay_long_enough_once_when_they_arrive(self):
        asked = []
        self.bridge.chat_time = lambda: asked.append(1)
        self.controller.talk_marked = False
        self.look()
        self.look()
        self.assertEqual(asked, [1])

    def test_say_something_else_opens_the_games_chat_box_for_them_once(self):
        opened = []
        self.bridge.open_chat = lambda: opened.append(1)
        self.open()
        self.bridge.pick(4)
        self.look()
        self.look()
        self.look()
        self.assertEqual(opened, [1])                               # once, when the conversation screen has gone
        self.assertEqual(self.controller.talk.get('phase'), 'typing')

    def test_say_something_else_lets_them_type_and_the_answer_returns_to_the_screen(self):
        self.open()
        self.bridge.pick(4)
        self.look()
        self.assertEqual(len(Mind.calls), 1)                        # nothing is asked until they type
        self.assertEqual(self.controller.talk, dict(phase='typing'))
        self.controller.unanswered.append('What do you make of this place?')
        self.look()
        self.assertEqual(Mind.calls[1]['message'], 'What do you make of this place?')
        self.assertTrue(Mind.calls[1]['talk'])
        self.assertEqual(len(self.bridge.opened), 2)

    def test_leaving_ends_it_and_nothing_more_is_asked(self):
        self.open()
        self.bridge.pick(5)
        self.look(2)
        self.assertIsNone(self.controller.talk)
        self.assertEqual(len(Mind.calls), 1)

    def test_closing_the_screen_without_choosing_ends_it(self):
        self.open()
        self.bridge.state = dict(self.bridge.state, running=False)
        self.look()
        self.assertIsNone(self.controller.talk)

    def test_typed_lines_outside_a_conversation_still_go_to_the_chat(self):
        self.look()
        self.controller.unanswered.append('Are you hurt?')
        self.look()
        self.assertFalse(Mind.calls[0]['talk'])
        self.assertEqual(self.bridge.opened, [])
        self.assertEqual(len(self.spoken_in_chat()), 1)

    def test_if_the_screen_cannot_open_the_reply_goes_to_the_chat(self):
        self.look()
        self.bridge.refuse = 'another screen or conversation is up'
        self.bridge.clicks += 1
        self.look()
        self.assertEqual(len(self.spoken_in_chat()), 1)
        self.assertIsNone(self.controller.talk)
        self.assertIn('could not be opened', self.controller.snapshot()['last_action'])

    def test_if_no_answer_comes_the_screen_is_not_left_waiting(self):
        self.open()
        Mind.fail = Player2Error('Player2 is unavailable or timed out; no reply was given.')
        self.bridge.pick(0)
        self.look()
        self.assertIsNone(self.controller.talk)
        self.assertEqual(self.bridge.closed, 1)

    def test_one_click_is_one_conversation(self):
        self.open()
        self.bridge.pick(5)
        self.look(3)
        self.assertEqual(len(self.bridge.opened), 1)
        self.bridge.clicks += 1
        self.look()
        self.assertEqual(len(self.bridge.opened), 2)

    def test_the_reply_is_shown_what_they_did(self):
        text = memory_briefing(dict(recent=[], recalled=[], unknown=[], places=[], talk='They tried to talk you into this, and it did not work on you.'))
        self.assertIn('WHAT THEY JUST DID\nThey tried to talk you into this', text)

    def test_wave12_option_pronouns_recent_dedup_empty_filtering_and_named_turn_to_talk(self):
        from kotor_player2.persona import seen_health

        rules_male = talk.options_rules('Kellar', gender='male', recent_labels=['Ask about his past'])
        self.assertIn('Kellar', rules_male)
        self.assertIn('"his"/"him"', rules_male)
        self.assertIn('Ask about his past', rules_male)
        self.assertIn('empty": true', rules_male)

        # Normalize stray their/them for single male companion while preserving plural inanimate nouns
        opts = [
            dict(label='[Persuade] Challenge their motives', line='Wait.', attempt='persuade', hard='easy'),
            dict(label='Check the lockers and open them', line='Check those lockers.', attempt='none', hard='easy'),
            dict(label='Ask about his past', line='Where are you from?', attempt='none', hard='easy'),
            dict(label='Offer a medpac', line='Take this.', attempt='none', hard='easy'),
        ]
        cleaned = talk.fit_options(opts, recent_labels=['Ask about his past'], gender='male')
        labels = [o['label'] for o in cleaned]
        self.assertIn('Challenge his motives', labels)
        self.assertIn('Check the lockers and open them', labels)
        self.assertNotIn('Ask about his past', labels)
        self.assertGreaterEqual(len(cleaned), 2)

        # turn_to_talk + seen_health(keep_empty=False) + OBSERVED NOW leader name
        named = talk.turn_to_talk('Lisper')
        self.assertIn('Lisper', named)
        self.assertIn('not Trask', named)
        self.assertTrue(talk.is_turn_to_talk(named))
        self.assertTrue(talk.is_turn_to_talk(talk.TURN_TO_TALK))
        self.assertEqual(talk.turn_to_talk(''), talk.TURN_TO_TALK)

        ctx = dict(
            leader=dict(id=2, name='Lisper', hp=20, maxhp=20),
            nearby=[
                dict(id=85, name='Footlocker', type='placeable', empty=True, container=True, dist=2.0),
                dict(id=86, name='Plasteel cylinder', type='placeable', empty=False, container=True, dist=4.0),
            ],
        )
        self.assertEqual([x['id'] for x in seen_health(ctx, keep_empty=True)['nearby']], [85, 86])
        self.assertEqual([x['id'] for x in seen_health(ctx, keep_empty=False)['nearby']], [86])

        client = Player2Client(GAME_ID)
        prof = dict(name='Kellar', personality='', sheet=sheet('Kellar'), history=[], memories=[],
                    build=dict(class_name='soldier', gender='male', skill_priority=[]), actual_build=None)
        req_msgs = client._decision_request(prof, named, ctx, talk=True)[0][0]['content']
        self.assertIn('speaking directly to Lisper', req_msgs)
        self.assertNotIn('Footlocker', req_msgs.split('OBSERVED NOW')[1])


if __name__ == '__main__':
    unittest.main()
