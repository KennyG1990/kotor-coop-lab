"""Every structured Player2 call works whichever model the player has chosen: the free model, a stronger
one, a Claude model, or one that reasons before it answers. The shapes below are the ones those models'
providers give; the calls must read all of them and must never show or use a model's thinking."""
import io
import json
import os
from pathlib import Path
import sys
import unittest
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID  # noqa: E402
from test_reader import a_reading  # noqa: E402

from kotor_player2.player2 import (LEVEL_SCHEMA, Player2Client, Player2Error, answer_text, api_base, json_in,  # noqa: E402
                                   shape_note)
from kotor_player2.reader import READING_SCHEMA  # noqa: E402

GOOD = json.dumps(a_reading())


class Line:
    """Stands in for the connection to the Player2 app: gives the prepared answers in turn, keeps what was sent."""
    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []

    def open(self, request, timeout):
        self.sent.append(dict(url=request.full_url, payload=json.loads(request.data),
                              headers={k.lower(): v for k, v in request.header_items()}))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(json.dumps(answer).encode())


def reply(content, finish='stop', model='some-model', **message):
    return dict(model=model, usage=dict(total_tokens=321),
                choices=[dict(finish_reason=finish, message=dict(role='assistant', content=content, **message))])


def read(*answers):
    line = Line(*answers)
    client = Player2Client(GAME_ID, opener=line)
    return client.read_line('Dessa', 'What did we do on Tatooine?', places=['Tatooine']), line, client


class AnswersInEveryShape(unittest.TestCase):
    def test_a_plain_json_string(self):
        got, line, client = read(reply(GOOD, model='gpt-oss-120b'))
        self.assertEqual(got['places'], ['Tatooine'])
        self.assertEqual((len(line.sent), client.last_model, client.last_usage['total_tokens']), (1, 'gpt-oss-120b', 321))

    def test_a_list_of_parts_with_thinking_as_claude_models_give(self):
        parts = [dict(type='thinking', thinking='The partner asks about Tatooine. I should answer as JSON.'),
                 dict(type='text', text=GOOD)]
        got, line, _ = read(reply(parts, model='claude-sonnet-5-5'))
        self.assertEqual((got['attempt'], len(line.sent)), ('ask', 1))

    def test_thinking_written_into_the_text(self):
        got, _, _ = read(reply('<think>They mean the desert world. {"not": "this"}</think>\n' + GOOD))
        self.assertEqual(got['places'], ['Tatooine'])

    def test_a_code_fence_or_a_sentence_around_the_answer(self):
        self.assertEqual(read(reply('```json\n' + GOOD + '\n```'))[0]['attempt'], 'ask')
        self.assertEqual(read(reply('Here is my reading:\n' + GOOD + '\nLet me know if you need more.'))[0]['attempt'], 'ask')

    def test_reasoning_kept_apart_from_the_answer_is_ignored(self):
        got, _, _ = read(reply(GOOD, reasoning_content='{"attempt": "pressure"} is what I first thought.'))
        self.assertEqual(got['attempt'], 'ask')

    def test_an_empty_answer_gets_more_room_and_another_try(self):
        got, line, _ = read(reply('', finish='length'), reply(None), reply(GOOD))
        self.assertEqual(got['attempt'], 'ask')
        rooms = [sent['payload']['max_tokens'] for sent in line.sent]
        self.assertEqual(len(rooms), 3)
        self.assertTrue(rooms[0] >= 1500 and rooms[1] == rooms[0] * 2 and rooms[2] == rooms[1] * 2)

    def test_an_answer_empty_twice_is_asked_for_once_more_in_plain_words_only(self):
        got, line, _ = read(reply(''), reply(''), reply(GOOD))
        self.assertEqual(got['attempt'], 'ask')
        self.assertIn('response_format', line.sent[1]['payload'])
        self.assertNotIn('response_format', line.sent[2]['payload'])
        self.assertIn('Answer with one JSON object', line.sent[2]['payload']['messages'][0]['content'])

    def test_an_answer_cut_off_mid_way_is_tried_again(self):
        got, line, _ = read(reply(GOOD[:60], finish='length'), reply(GOOD))
        self.assertEqual((got['attempt'], len(line.sent)), ('ask', 2))

    def test_a_model_that_refuses_a_schema_or_a_temperature_is_asked_without_them(self):
        got, line, _ = read(HTTPError('local', 400, 'temperature is not supported with thinking', {}, None), reply(GOOD))
        self.assertEqual(got['attempt'], 'ask')
        first, second = line.sent[0]['payload'], line.sent[1]['payload']
        self.assertIn('response_format', first)
        self.assertIn('temperature', first)
        self.assertNotIn('response_format', second)
        self.assertNotIn('temperature', second)
        self.assertIn('Answer with one JSON object', second['messages'][0]['content'])

    def test_a_fault_on_the_providers_side_is_sent_again_unchanged(self):
        # Player2 now and then routes a request somewhere that refuses it; the same request goes through on another try.
        fault = lambda: HTTPError('local', 400, 'Bad Request', {}, io.BytesIO(
            b'{"error": {"message": "user input rejected: Extra inputs are not permitted"}}'))
        got, line, _ = read(fault(), fault(), HTTPError('local', 502, 'Bad Gateway', {}, None), reply(GOOD))
        self.assertEqual((got['attempt'], len(line.sent)), ('ask', 4))
        self.assertIn('response_format', line.sent[3]['payload'])     # nothing was taken out of the request for it

    def test_a_fault_that_does_not_pass_is_reported_with_the_providers_reason(self):
        fault = lambda: HTTPError('local', 400, 'Bad Request', {}, io.BytesIO(b'{"error": {"message": "user input rejected"}}'))
        with self.assertRaisesRegex(Player2Error, 'HTTP 400.*user input rejected'):
            read(*[fault() for _ in range(8)])

    def test_three_broken_answers_is_a_failure_that_says_so(self):
        with self.assertRaisesRegex(Player2Error, 'invalid structured answer'):
            read(reply('I would rather not.'), reply('{"attempt": "ask"}'), reply(''))

    def test_not_signed_in_or_out_of_credit_is_not_tried_again(self):
        for code, words in ((401, 'Sign in'), (402, 'insufficient credits'), (429, 'rate limiting')):
            line = Line(HTTPError('local', code, 'no', {}, None), reply(GOOD))
            with self.assertRaisesRegex(Player2Error, words):
                Player2Client(GAME_ID, opener=line).read_line('Dessa', 'x')
            self.assertEqual(len(line.sent), 1)

    def test_a_wrong_answer_in_the_right_shape_is_still_refused(self):
        bad = json.dumps(dict(a_reading(), attempt='seduce'))
        with self.assertRaises(Player2Error):
            read(reply(bad), reply(bad), reply(bad))


class ReadingAndAnsweringTogether(unittest.TestCase):
    """One request that checks the hot-path gate and, when clear/present, answers it (Player2Client.read_and_answer)."""
    ANSWER = dict(reply='Close behind you.', intent=dict(kind='follow', target_id=None, skill=None), build=None, remember=[])

    def ask(self, response_obj, talk=False):
        from test_character_sheet import sheet
        line = Line(reply(json.dumps(response_obj)))
        who = dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[], actual_build=None,
                   build=dict(class_name='scout', gender='female', skill_priority=[]))
        memory = dict(recent=['Carth joined the party.'], recalled=[], unknown=[], places=['Taris'], unsearched=True)
        got = Player2Client(GAME_ID, opener=line).read_and_answer(who, 'Stay close.', dict(module='tar_m02ac'), memory=memory,
                                                                  talk=talk, place='Upper City on Taris', hours=2, places=['Taris'])
        return got, line.sent[0]['payload']

    def hot(self, **changes):
        base = dict(needs_memory=False, claim=False, vague=False, reply='Close behind you.',
                    intent=dict(kind='follow', target_id=None, skill=None))
        base.update(changes)
        return base

    def plain(self, **changes):
        return a_reading(reading='The partner tells Dessa to stay close.', attempt='direct', needs_memory=False, places=[],
                         people=[], search=[], **changes)

    def test_the_request_is_the_replys_own_with_the_reading_asked_for_first(self):
        (reading, answer), payload = self.ask(self.hot())
        system = payload['messages'][0]['content']
        self.assertIn('HARD RULES', system)                                   # the reply's own request
        self.assertIn('BEFORE YOU ANSWER: SET ALL THREE GATE BOOLEANS INDEPENDENTLY', system)
        # Seen in a hidden game on the one-call default: "a locked computer terminal ahead" was read as unclear and
        # answered with "can you point out its ID?".
        self.assertIn('A thing your partner names is clear even when it is not among what you can see under OBSERVED NOW', system)
        self.assertIn('You never need a number or an ID for a thing to understand a line about it.', system)
        self.assertIn('never say one aloud, and never ask your partner for one', system)
        self.assertIn("needs_memory: true if the partner's line refers to anything from before the recent turns", system)
        self.assertIn('PLACES YOU HAVE BEEN WITH THEM: Taris', system)
        self.assertIn('YOUR MEMORY HAS NOT BEEN SEARCHED YET', system)
        self.assertNotIn('your memory holds nothing that matches', system)
        shape = system.split('Answer with one JSON object')[1]
        self.assertIn('"needs_memory": boolean', shape)
        self.assertIn('"claim": boolean', shape)
        self.assertIn('"vague": boolean', shape)
        self.assertIn('"reply": string', shape)
        self.assertNotIn('"landed"', shape)
        self.assertNotIn('"reading"', shape)
        self.assertNotIn('"thought"', shape)
        self.assertEqual(payload['response_format'], dict(type='json_object'))
        self.assertEqual((reading['_slim'], reading['needs_memory'], answer['reply'], answer['_slim']),
                         (True, False, 'Close behind you.', True))

    def test_an_answer_to_a_line_that_leans_on_the_past_is_thrown_away(self):
        (reading, answer), _ = self.ask(self.hot(needs_memory=True))
        self.assertTrue(reading['needs_memory'])
        self.assertIsNone(answer)
        (reading, answer), _ = self.ask(self.hot(claim=True))
        self.assertTrue(reading['claim'])
        self.assertIsNone(answer)

    def test_an_answer_to_a_line_they_could_not_follow_is_thrown_away(self):
        (reading, answer), _ = self.ask(self.hot(vague=True))
        self.assertEqual(reading['clear'], 'vague')
        self.assertIsNone(answer)

    def test_a_broken_answer_keeps_the_reading(self):
        (reading, answer), _ = self.ask(dict(needs_memory=False, claim=False, vague=False, reply='', intent='follow'))
        self.assertFalse(reading['needs_memory'])
        self.assertIsNone(answer)
        (reading, answer), _ = self.ask(dict(needs_memory=False, claim=False, vague=False))
        self.assertIsNone(answer)

    def test_a_broken_reading_is_a_failure(self):
        with self.assertRaises(Player2Error):
            line = Line(*[reply(json.dumps(dict(reply='Stay close.', intent=dict(kind='follow', target_id=None, skill=None))))] * 3)
            Player2Client(GAME_ID, opener=line).read_and_answer(
                dict(name='Dessa', personality='A medic.', sheet=None, history=[], memories=[], actual_build=None,
                     build=dict(class_name='scout', gender='female', skill_priority=[])), 'Stay close.', dict(module='x'))

    def test_with_the_conversation_screen_open_the_answer_carries_options(self):
        options = [dict(label='Ask about the ship', line='What happened on the ship before I found you?', attempt='ask', hard='none')]
        (reading, answer), payload = self.ask(self.hot(options=options), talk=True)
        shape = payload['messages'][0]['content'].split('Answer with one JSON object')[1]
        self.assertIn('"options": list of', shape)
        self.assertIn('options', answer)

    def test_legacy_nested_read_and_answer_still_supported(self):
        (reading, answer), _ = self.ask(dict(read=self.plain(), answer=self.ANSWER))
        self.assertEqual((reading['attempt'], answer['reply']), ('direct', 'Close behind you.'))
        self.assertNotIn('_slim', reading)
        self.assertNotIn('_slim', answer)


class WhatIsAsked(unittest.TestCase):
    def test_the_shape_is_asked_for_in_plain_words_and_the_provider_only_for_a_json_object(self):
        # Holding the provider to the schema cost 1.5 to 2 seconds a call on the free model; the words carry the shape.
        _, line, _ = read(reply(GOOD))
        payload = line.sent[0]['payload']
        self.assertEqual(payload['response_format'], dict(type='json_object'))
        for field in READING_SCHEMA['required']:
            self.assertIn('"' + field + '"', payload['messages'][0]['content'])
        system = payload['messages'][0]['content']
        self.assertIn('Answer with one JSON object and nothing else', system)
        self.assertIn('"attempt": one of "ask", "tell"', system)
        self.assertIn('"hours_ago": number or null', system)
        self.assertIn('"search": list of string', system)
        self.assertEqual(payload['messages'][-1]['role'], 'user')

    def test_the_note_names_every_field_of_any_schema(self):
        note = shape_note(LEVEL_SCHEMA)
        for field in LEVEL_SCHEMA['required']:
            self.assertIn('"' + field + '"', note)
        self.assertIn('"skills": list of {"id": integer, "ranks": integer}', note)

    def test_every_call_leaves_room_for_a_model_that_thinks_first(self):
        line = Line(reply(json.dumps(dict(ability=None, skills=[], feats=[], powers=[], why='x'))))
        client = Player2Client(GAME_ID, opener=line)
        profile = dict(name='Dessa', personality='A field medic.', sheet=None, history=[], memories=[])
        options = {'class': 2, 'className': 'Scoundrel', 'level': 2, 'ability': dict(due=False, scores=[]),
                   'skills': dict(points=1, list=[]), 'feats': dict(choices=0, candidates=[]),
                   'powers': dict(choices=0, candidates=[]), 'recommended': 'c2|a-1|s|f|p'}
        client.choose_level(profile, options)
        self.assertGreaterEqual(line.sent[0]['payload']['max_tokens'], 1500)

    def test_the_test_tools_can_call_through_a_profile_the_player_made(self):
        self.assertTrue(api_base().endswith('/v1'))
        self.assertTrue(api_base('kotor-claude').endswith('/kotor-claude/v1'))
        with self.assertRaises(Player2Error):
            api_base('../etc')
        line = Line(reply(GOOD))
        Player2Client(GAME_ID, opener=line, ai_profile='kotor-claude').read_line('Dessa', 'x')
        self.assertIn('/kotor-claude/v1/chat/completions', line.sent[0]['url'])
        os.environ['KOTOR_PLAYER2_AI_PROFILE'] = 'kotor-strong'
        try:
            self.assertEqual(Player2Client(GAME_ID).ai_profile, 'kotor-strong')
        finally:
            del os.environ['KOTOR_PLAYER2_AI_PROFILE']
        self.assertIsNone(Player2Client(GAME_ID).ai_profile)


class ThePieces(unittest.TestCase):
    def test_only_text_parts_are_the_answer(self):
        self.assertEqual(answer_text(dict(content=[dict(type='thinking', thinking='hm'), dict(type='text', text='a'),
                                                   'b', dict(type='tool_use', name='x'), dict(type='output_text', text='c')])), 'abc')
        self.assertEqual(answer_text(dict(content=None)), '')
        self.assertEqual(answer_text(None), '')
        self.assertEqual(answer_text(dict(content='<THINKING>x</THINKING> y')), 'y')

    def test_the_first_object_that_parses_is_taken(self):
        self.assertEqual(json_in('{"a": 1}'), {'a': 1})
        self.assertEqual(json_in('note {not json} then {"a": {"b": 2}} end'), {'a': {'b': 2}})
        for nothing in ('', 'no object here', '[1, 2]', '{"a": '):
            with self.assertRaises(ValueError):
                json_in(nothing)


if __name__ == '__main__':
    unittest.main()
