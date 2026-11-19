"""The companion's memory: the permanent record, the witness that writes it, and recall from it."""
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journey  # noqa: E402

from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import memory_briefing  # noqa: E402
from kotor_player2.player2 import EMBED_DIMS, EMBED_MODEL, Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.recall import VectorIndex, recall, remember_for, time_window, unit, worlds_in  # noqa: E402
from kotor_player2.record import Record  # noqa: E402
from kotor_player2.witness import Witness  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'


def temp_dir():
    home = Path(__file__).resolve().parents[1] / 'local/unit-tests'
    home.mkdir(parents=True, exist_ok=True)
    return tempfile.TemporaryDirectory(dir=home, ignore_cleanup_errors=True)   # on the project's own drive


class RecordCase(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.path = Path(self.temp.name) / 'veya.record.sqlite'
        self.record = Record(self.path)

    def tearDown(self):
        self.record.close()
        self.temp.cleanup()


class TheRecordKeepsEverything(RecordCase):
    def test_an_entry_is_written_with_where_when_and_how(self):
        entry_id = self.record.append('fight', 'Fought two Sith Troopers.', how='saw', played=120,
                                      module='tar_m02ac', area='Upper City South', people=['Sith Trooper'])
        entry = self.record.select(ids=[entry_id])[0]
        self.assertEqual((entry['planet'], entry['area'], entry['how'], entry['played'], entry['people']),
                         ('Taris', 'Upper City South', 'saw', 120, ['Sith Trooper']))

    def test_the_database_itself_refuses_to_change_or_remove_an_entry(self):
        self.record.append('noted', 'They kept their word.', how='concluded', played=10)
        with self.assertRaises(sqlite3.DatabaseError):
            self.record.db.execute("UPDATE entries SET text = 'They broke it.'")
        with self.assertRaises(sqlite3.DatabaseError):
            self.record.db.execute('DELETE FROM entries')
        self.assertEqual(self.record.select()[0]['text'], 'They kept their word.')

    def test_there_is_no_method_that_deletes(self):
        public = [name for name in dir(Record) if not name.startswith('_')]
        self.assertFalse([name for name in public if any(word in name.lower() for word in ('delete', 'remove', 'forget', 'prune', 'trim'))])

    def test_it_is_all_still_there_after_closing_and_opening_again(self):
        for n in range(50):
            self.record.append('said_self', f'"Line {n}."', how='said', played=n * 60)
        self.record.close()
        self.record = Record(self.path)
        self.assertEqual(self.record.count(), 50)
        self.assertEqual(self.record.last_played, 49 * 60)

    def test_unknown_kinds_and_empty_entries_are_refused(self):
        with self.assertRaises(ValueError):
            self.record.append('gossip', 'x', how='saw')
        with self.assertRaises(ValueError):
            self.record.append('noted', '   ', how='saw')
        with self.assertRaises(ValueError):
            self.record.append('noted', 'x', how='imagined')

    def test_a_file_that_is_not_a_record_is_set_aside_not_written_over(self):
        self.record.close()
        self.path.write_bytes(b'this is not a database at all' * 200)
        self.record = Record(self.path)
        self.record.append('noted', 'A fresh start.', how='concluded', played=1)
        aside = list(self.path.parent.glob('*.unreadable-*'))
        self.assertEqual(len(aside), 1)
        self.assertTrue(aside[0].read_bytes().startswith(b'this is not a database'))

    def test_sixty_hours_of_entries_stay_quick_to_write_and_read(self):
        began = time.perf_counter()
        for n in range(20000):
            self.record.append('said_self', f'"Small talk number {n} about nothing much."', how='said', played=n * 10)
        self.assertEqual(self.record.count(), 20000)
        wrote = time.perf_counter() - began
        began = time.perf_counter()
        self.record.append('noted', 'The pressure door failed at Hrakert Station.', how='saw', played=200010)
        found = self.record.search_words(['hrakert'])
        recent = self.record.select(limit=8)
        self.assertEqual(len(found), 1)
        self.assertEqual(len(recent), 8)
        self.assertLess(time.perf_counter() - began, 0.5)
        self.assertLess(wrote / 20000, 0.004)  # under 4 ms an entry, each one committed on its own


class TheRecordFollowsTheSave(RecordCase):
    def play(self):
        for played, text in ((1000, 'Reached the cantina.'), (3000, 'Lost the duel.'), (5000, 'Sold the droid.')):
            self.record.append('noted', text, how='saw', played=played)

    def texts(self):
        return [e['text'] for e in self.record.select(newest_first=False)]

    def test_loading_an_earlier_save_hides_what_came_after_it_without_deleting(self):
        self.play()
        self.assertTrue(self.record.note_played(2000))
        self.assertEqual(self.texts(), ['Reached the cantina.'])
        self.assertEqual(self.record.count(visible_only=False), 3)
        self.record.append('noted', 'Won the duel this time.', how='saw', played=2100)
        self.assertEqual(self.texts(), ['Reached the cantina.', 'Won the duel this time.'])
        self.assertEqual(self.record.search_words(['droid']), [])
        self.assertEqual(self.record.count(visible_only=False), 4)

    def test_ordinary_play_and_small_clock_wobbles_do_not_branch(self):
        self.play()
        self.assertFalse(self.record.note_played(5001))
        self.assertFalse(self.record.note_played(4990))
        self.assertEqual(len(self.texts()), 3)

    def test_a_second_reload_keeps_only_what_both_timelines_share(self):
        self.play()
        self.record.note_played(2000)
        self.record.append('noted', 'Second attempt.', how='saw', played=2500)
        self.record.note_played(1500)
        self.assertEqual(self.texts(), ['Reached the cantina.'])
        self.record.append('noted', 'Third attempt.', how='saw', played=1600)
        self.assertEqual(self.texts(), ['Reached the cantina.', 'Third attempt.'])

    def test_the_branch_is_remembered_across_a_restart(self):
        self.play()
        self.record.note_played(2000)
        self.record.close()
        self.record = Record(self.path)
        self.assertEqual(self.texts(), ['Reached the cantina.'])


def host(module='tar_m02ac', party=None, nearby=None, **extra):
    state = dict(module=module, area='m02ac', screen='in_game', leader=2,
                 party=party or [dict(id=2, name='Ganis', hp=20, maxhp=20, level=3, inCombat=False, dead=False)],
                 nearby=nearby or [], combat=[], conversation=None)
    state.update(extra)
    return state


def place(played, area='Upper City South'):
    return dict(playedSeconds=played, areaName=area, moduleName='Taris')


class TheWitnessWritesWhatHappened(RecordCase):
    def setUp(self):
        super().setUp()
        self.witness = Witness(self.record, 'Veya')

    def texts(self, kind=None):
        return [e['text'] for e in self.record.select(kinds=(kind,) if kind else None, newest_first=False)]

    def test_arriving_is_written_once_per_place(self):
        self.witness.see(host(), place(10))
        self.witness.see(host(), place(11))
        self.witness.see(host(module='tar_m03aa'), place(60, 'Lower City'))
        self.assertEqual(self.texts('arrival'), ['Arrived at Upper City South on Taris.', 'Arrived at Lower City on Taris.'])

    def test_reconnecting_in_the_same_place_does_not_arrive_again(self):
        self.witness.see(host(), place(10))
        Witness(self.record, 'Veya').see(host(), place(500))
        self.assertEqual(len(self.texts('arrival')), 1)

    def test_without_area_names_from_the_engine_the_planet_still_goes_down(self):
        self.witness.see(host(), None)
        self.assertEqual(self.record.select()[0]['planet'], 'Taris')

    def test_a_line_of_conversation_is_heard_once_with_its_speaker(self):
        talk = dict(dialog='tar02_guard', entry=4, text='Move along, citizen.', speakerId=77, speaker='tar02_guard01')
        guard = [dict(id=77, name='Sith Guard', type='creature')]
        self.witness.see(host(nearby=guard, conversation=talk), place(10))
        self.witness.see(host(nearby=guard, conversation=talk), place(11))
        self.witness.see(host(nearby=guard, conversation=dict(talk, entry=5, text='I said move.')), place(12))
        self.assertEqual(self.texts('conversation'), ['Sith Guard said: "Move along, citizen."', 'Sith Guard said: "I said move."'])
        self.assertEqual(self.record.select(kinds=('conversation',))[0]['how'], 'heard')

    def test_a_fight_is_summed_up_when_it_ends(self):
        troopers = [dict(id=50, name='Sith Trooper', type='creature', hostile=True, hp=30, dead=False),
                    dict(id=51, name='Sith Trooper', type='creature', hostile=True, hp=30, dead=False),
                    dict(id=52, name='Sith Officer', type='creature', hostile=True, hp=40, dead=False)]
        leader = dict(id=2, name='Ganis', hp=20, maxhp=20, level=3, inCombat=True, dead=False)
        self.witness.see(host(), place(10))
        self.witness.see(host(party=[leader], nearby=troopers, combat=[1]), place(20))
        dead = [dict(t, dead=True, hp=0) for t in troopers]
        hurt = dict(leader, hp=11, inCombat=False)
        for second in range(4):
            self.witness.see(host(party=[hurt], nearby=dead), place(30 + second))
        fights = self.texts('fight')
        self.assertEqual(len(fights), 1)
        self.assertIn('two Sith Troopers and a Sith Officer', fights[0])
        self.assertIn('All of them went down.', fights[0])
        self.assertIn('Ganis came out of it hurt.', fights[0])

    def test_someone_falling_and_someone_levelling_are_written(self):
        leader = dict(id=2, name='Ganis', hp=20, maxhp=20, level=3, inCombat=True, dead=False)
        self.witness.see(host(party=[leader], combat=[1]), place(10))
        self.witness.see(host(party=[dict(leader, hp=0, dead=True)], combat=[1]), place(11))
        self.witness.see(host(party=[dict(leader, level=4, inCombat=False)]), place(200))
        self.assertEqual(self.texts('fell'), ['Ganis went down in the fight.'])
        self.assertEqual(self.texts('level'), ['Ganis reached level 4.'])

    def test_joining_and_leaving_the_party_are_written(self):
        ganis = dict(id=2, name='Ganis', hp=20, maxhp=20, level=3)
        carth = dict(id=9, name='Carth', hp=30, maxhp=30, level=3)
        self.witness.see(host(party=[ganis]), place(10))
        self.witness.see(host(party=[ganis, carth]), place(20))
        self.witness.see(host(party=[ganis]), place(30))
        self.assertEqual(self.texts('party'), ['Carth joined the party.', 'Carth left the party.'])

    def test_an_earlier_save_being_loaded_starts_the_witness_afresh(self):
        self.witness.see(host(), place(100))
        self.witness.see(host(module='tar_m03aa'), place(4000, 'Lower City'))
        self.witness.see(host(), place(150))
        self.assertEqual(self.texts('arrival'), ['Arrived at Upper City South on Taris.'])


class JourneyCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = temp_dir()
        cls.record = Record(Path(cls.temp.name) / 'journey.record.sqlite')
        cls.ids, cls.now = journey.build(cls.record)

    @classmethod
    def tearDownClass(cls):
        cls.record.close()
        cls.temp.cleanup()

    def found(self, question, **options):
        return recall(self.record, question, self.now, **options)


class RecallFindsWhatBearsOnTheQuestion(JourneyCase):
    def test_a_planet_question_returns_that_planet_and_only_that_planet(self):
        result = self.found('What did we do on Tatooine?')
        self.assertGreaterEqual(len(result['entries']), 4)
        self.assertEqual({e['planet'] for e in result['entries']}, {'Tatooine'})
        self.assertTrue([e for e in result['entries'] if e['kind'] in ('fight', 'arrival')])
        self.assertEqual([e['played'] for e in result['entries']], sorted(e['played'] for e in result['entries']))

    def test_an_exact_name_is_found_across_thirty_hours(self):
        for question, key in (('Who was Marek Vossen?', 'vossen'), ('What happened with that Trandoshan, Krossk?', 'duel'),
                              ('What did I tell you about the freighter I grew up on?', 'freighter'),
                              ('What did I promise you about Telos?', 'promise')):
            self.assertIn(self.ids[key], [e['id'] for e in self.found(question)['entries']], question)

    def test_a_place_never_visited_gives_nothing_and_says_so(self):
        korriban = self.found('What did we do on Korriban?')
        self.assertEqual(korriban['entries'], [])
        self.assertEqual(korriban['unknown'], ['Korriban'])
        alderaan = self.found('Tell me about the battle on Alderaan.')
        self.assertEqual(alderaan['unknown'], ['Alderaan'])
        self.assertFalse([e for e in alderaan['entries'] if 'alderaan' in e['text'].lower()])

    def test_how_we_first_met_looks_at_the_start(self):
        result = self.found('How did you and I first meet?')
        self.assertTrue(result['entries'])
        self.assertTrue(all(e['planet'] == 'the Endar Spire' for e in result['entries']))

    def test_hours_ago_points_at_that_stretch_of_the_journey(self):
        result = self.found('What were we doing about ten hours ago?')
        self.assertTrue(result['entries'])
        for entry in result['entries']:
            self.assertLess(abs((self.now - entry['played']) - 36000), 36000 * 0.36 + 601)

    def test_meaning_finds_what_shares_no_words_with_the_question(self):
        waiting = self.record.without_vectors(EMBED_MODEL, 5000)
        vectors = journey.fake_embed([w['text'] for w in waiting])
        self.record.store_vectors(EMBED_MODEL, 256, {w['id']: unit(v).tobytes() for w, v in zip(waiting, vectors)})
        index = VectorIndex()
        for question, key in (('Who was it that patched up your injuries back then?', 'surgeon'),
                              ('Remember when we nearly went under in all that water?', 'drowned'),
                              ('Have I ever done something you were ashamed to stand by for?', 'cruelty')):
            words_only = [e['id'] for e in self.found(question)['entries']]
            with_meaning = [e['id'] for e in self.found(question, embed=journey.fake_embed, model=EMBED_MODEL, index=index)['entries']]
            self.assertNotIn(self.ids[key], words_only, question)
            self.assertIn(self.ids[key], with_meaning, question)


class WhatTheGameSawComesFirst(RecordCase):
    def test_the_games_receipt_is_always_shown_however_many_events_follow(self):
        # The false belief seen in play: they "remembered" being handed a medpac that went to the player. The game
        # wrote what happened; their own note said otherwise and could win a search. Now the receipt is always shown.
        self.record.append('noted', 'Jia gave a medpac to the player.', how='saw', played=100, people=['Jia'])
        self.record.append('noted', 'Jia handed me the medpac.', how='concluded', played=110)
        for n in range(10):
            self.record.append('arrival', f'Arrived in room {n}.', how='saw', played=200 + n, module='tar_m02aa')
        memory = remember_for(self.record, 'Who has the medpac?', 300, mode='keyword')
        shown = '\n'.join(memory['recent'])
        self.assertIn('Jia gave a medpac to the player.', shown)
        self.assertNotIn('Jia handed me the medpac.', shown)       # their own conclusion is not a receipt
        self.assertLess(shown.index('medpac'), shown.index('room 9'))   # oldest first, in order of play
        self.assertIn('What you saw outweighs what you concluded', memory_briefing(memory))

    def test_only_the_latest_receipts_and_never_twice(self):
        for n in range(8):
            self.record.append('noted', f'The player handed over thing {n}.', how='saw', played=n)
        memory = remember_for(self.record, 'What did I hand over?', 100, mode='keyword')
        receipts = [line for line in memory['recent'] if 'handed over' in line]
        self.assertEqual([line[-8:] for line in receipts], [f'thing {n}.' for n in (4, 5, 6, 7)])
        self.assertFalse([line for line in memory['recalled'] if line in memory['recent']])


class WhatGoesInFrontOfTheModel(JourneyCase):
    def test_the_memory_part_is_labelled_and_stays_inside_its_budget(self):
        memory = remember_for(self.record, 'What did we do on Tatooine?', self.now, mode='keyword')
        self.assertTrue(memory['recalled'])
        for line in memory['recalled']:
            self.assertRegex(line, r'^\[about \d+ hours of travel ago · Tatooine, .+ · you (saw|heard|said|concluded) this\] ')
        self.assertLessEqual(sum(len(line) for line in memory['recalled']), 2400)
        self.assertEqual(memory['places'][0], 'the Endar Spire')
        self.assertEqual(memory['count'], self.record.count())

    def test_the_packet_is_the_same_size_however_long_the_journey(self):
        long = remember_for(self.record, 'Who was Marek Vossen?', self.now, mode='keyword')
        self.assertLessEqual(len(long['recent']), 6 + 4)   # six events and the game's four latest receipts
        self.assertLessEqual(len(long['recalled']), 6)
        self.assertLess(len(memory_briefing(long)), 6000)

    def test_off_gives_only_what_just_happened_and_stage_directions_are_not_searched(self):
        self.assertEqual(remember_for(self.record, 'Who was Marek Vossen?', self.now, mode='off')['recalled'], [])
        self.assertEqual(remember_for(self.record, '[Introduce yourself to Marek Vossen.]', self.now, mode='keyword')['recalled'], [])

    def test_the_model_is_told_plainly_when_memory_holds_nothing(self):
        text = memory_briefing(remember_for(self.record, 'What did we do on Korriban?', self.now, mode='keyword'))
        self.assertIn('You have no memory of Korriban. You have never been there with them.', text)
        self.assertIn('(your memory holds nothing that matches)', text)
        self.assertIn('MEMORY RULE', text)

    def test_the_reply_request_carries_the_memory_and_fewer_verbatim_turns(self):
        class Opener:
            def open(self, request, timeout):
                self.request = request
                answer = dict(reply='Vossen was the trader.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])
                return io.BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(answer)}}]}).encode())
        opener = Opener()
        with temp_dir() as temp:
            profile = ProfileStore(Path(temp) / 'p.json').snapshot()
            profile['history'] = [dict(role='user', content=f'line {n}') for n in range(30)]
            memory = remember_for(self.record, 'Who was Marek Vossen?', self.now, mode='keyword')
            Player2Client(GAME_ID, opener=opener).decide(profile, 'Who was Marek Vossen?', dict(connected=True), memory=memory)
        messages = json.loads(opener.request.data)['messages']
        self.assertIn('WHAT YOU REMEMBER THAT BEARS ON WHAT THEY JUST SAID', messages[0]['content'])
        self.assertIn('Marek Vossen said:', messages[0]['content'])
        self.assertIn('the game is the only authority on the present', messages[0]['content'])
        self.assertEqual(len(messages), 1 + 12 + 1)


class QuestionWords(unittest.TestCase):
    def test_worlds_are_recognised_even_when_never_visited(self):
        self.assertEqual(worlds_in('what about Tatooine and the Endar Spire'), (['the Endar Spire', 'Tatooine'], []))
        self.assertEqual(worlds_in('the battle on Alderaan'), ([], ['alderaan']))

    def test_time_phrases_become_a_window(self):
        low, high = time_window('what happened twenty hours ago', 100000)
        self.assertLess(low, 100000 - 72000)
        self.assertGreater(high, 100000 - 72000)
        self.assertEqual(time_window('when we first met', 5000), (0, None))
        self.assertIsNone(time_window('what do you think of the Sith', 5000))


class Embeddings(unittest.TestCase):
    def test_vectors_are_asked_for_as_this_game_under_the_memory_key(self):
        class Opener:
            def open(self, request, timeout):
                self.request = request
                rows = [dict(index=1, embedding=[0.0] * EMBED_DIMS), dict(index=0, embedding=[1.0] * EMBED_DIMS)]
                return io.BytesIO(json.dumps(dict(data=rows, model=EMBED_MODEL)).encode())
        opener = Opener()
        vectors = Player2Client(GAME_ID, opener=opener).embed(['first', 'second'])
        headers = dict((k.lower(), v) for k, v in opener.request.header_items())
        self.assertEqual((headers['player2-game-key'], headers['player2-resource']), (GAME_ID, 'companion-memory'))
        payload = json.loads(opener.request.data)
        self.assertEqual((payload['model'], payload['dimensions'], payload['input']), (EMBED_MODEL, EMBED_DIMS, ['first', 'second']))
        self.assertEqual(vectors[0][0], 1.0)  # put back in input order


class Guest:
    def __init__(self):
        self.commands = []

    def cmd(self, command):
        self.commands.append(command)
        return dict(ok=True, output=[])


class Bridge:
    def __init__(self):
        self.host, self.guest = object(), Guest()
        self.last_host_state = host()
        self.last_place = place(100)

    def observe(self):
        return dict(connected=True, actions_allowed=True, module=self.last_host_state['module'], own=dict(id=7))

    def ready(self):
        return False

    def follow(self):
        pass

    def intent(self, intent):
        return 'queued'

    def close(self):
        pass


class Client:
    asked = []

    def __init__(self, game_id):
        pass

    def embed(self, texts):
        return journey.fake_embed(texts)

    def decide(self, profile, message, context, memory=None):
        Client.asked.append((message, memory))
        return dict(reply='I remember.', intent=dict(kind='keep', target_id=None, skill=None), build=None,
                    remember=['They asked about the past.'])


class MemoryInTheRunningCompanion(unittest.TestCase):
    def setUp(self):
        Client.asked = []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'veya.json')
        self.profile.configure({'game_client_id': GAME_ID})
        self.controllers = []

    def tearDown(self):
        for controller in self.controllers:
            for pool in (controller.executor, controller.health_executor, controller.memory_executor):
                pool.shutdown(wait=True, cancel_futures=True)
            controller.close_memory()
        self.temp.cleanup()

    def controller(self):
        controller = Controller(self.temp.name, self.profile, bridge=Bridge(), client_factory=Client)
        controller._set(mode='player2')
        self.controllers.append(controller)
        return controller

    def settle(self, controller):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            controller.tick()
            if not controller.pending:
                return
            time.sleep(0.01)
        self.fail('The reply did not finish.')

    def test_what_happens_and_what_is_said_go_into_the_record(self):
        controller = self.controller()
        controller.tick()
        controller.submit('chat', 'Do you remember the cantina?')
        self.settle(controller)
        texts = [e['text'] for e in controller.record.select(newest_first=False)]
        self.assertEqual(texts, ['Arrived at Upper City South on Taris.', '"Do you remember the cantina?"',
                                 '"I remember."', 'They asked about the past.'])
        self.assertIn('Remembers 4 things', controller.snapshot()['memory'])

    def scene(self, controller, count, lines, connected, module='tar_m02ac'):
        controller.bridge.last_place = dict(place(100), dialog=dict(count=count, lines=lines))
        controller.bridge.observe = lambda: dict(connected=connected, actions_allowed=connected, module=module,
                                                 own=dict(id=7) if connected else None)
        controller.last_observe = 0
        controller.tick()
        return [e['text'] for e in controller.record.select(kinds=('conversation',), newest_first=False)]

    def test_a_scene_that_takes_their_body_away_is_still_heard(self):
        # Seen in hidden games, 2026-11-19: Trask's last words were never heard; their body was away for the scene.
        controller = self.controller()
        self.scene(controller, 3, ['Trask: Okay.'], True)
        heard = self.scene(controller, 5, ['Trask: Okay.', "Trask: There's something behind here.",
                                           'Trask: Damn - another Dark Jedi!'], False)
        self.assertEqual(heard, ['Trask said: "There\'s something behind here."', 'Trask said: "Damn - another Dark Jedi!"'])

    def test_nothing_is_heard_while_their_game_is_somewhere_else(self):
        controller = self.controller()
        self.scene(controller, 3, ['Trask: Okay.'], True)
        self.assertEqual(self.scene(controller, 5, ['Trask: Okay.', 'Carth: Far away.', 'Carth: Still far.'], False,
                                    module='end_m01aa'), [])
        self.assertEqual(self.scene(controller, 5, ['Trask: Okay.', 'Carth: Far away.', 'Carth: Still far.'], False,
                                    module=None), [])

    def test_the_next_session_still_remembers_and_recalls_it_for_the_model(self):
        first = self.controller()
        first.tick()
        first.submit('chat', 'My sister Liane is waiting on Dantooine.')
        self.settle(first)
        first.close_memory()
        second = self.controller()
        second.bridge.last_place = place(9000)
        second.tick()
        second.submit('chat', 'What did I tell you about Liane?')
        self.settle(second)
        message, memory = Client.asked[-1]
        self.assertEqual(message, 'What did I tell you about Liane?')
        self.assertTrue([line for line in memory['recalled'] if 'Liane is waiting on Dantooine' in line])
        self.assertTrue([line for line in memory['recalled'] if 'they told you this' in line])

    def test_a_new_person_starts_with_no_memories_and_the_old_record_is_kept(self):
        controller = self.controller()
        controller.tick()
        controller.submit('chat', 'Hello.')
        self.settle(controller)
        old = controller.record.count()
        self.assertGreater(old, 0)
        controller._retire_memory()
        self.assertEqual(controller._memory().count(), 0)
        kept = list(Path(self.temp.name).glob('*-retired-*.sqlite'))
        self.assertEqual(len(kept), 1)
        retired = Record(kept[0])
        self.assertEqual(retired.count(), old)
        retired.close()

    def test_a_memory_fault_does_not_silence_the_companion(self):
        controller = self.controller()
        controller.tick()
        controller.record.close()  # the next write will fail
        controller.submit('chat', 'Still there?')
        self.settle(controller)
        self.assertIn('coopsay "I remember."'.replace('"', ''), ' '.join(controller.bridge.guest.commands).replace('"', ''))
        self.assertIn('Memory', controller.snapshot()['memory'])


if __name__ == '__main__':
    unittest.main()
