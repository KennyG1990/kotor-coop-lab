"""The companion knows who else travels in the party, from the game's own list."""
import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402

from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402


class Channel:
    """Stands in for a game's control port: fixed answers by command."""
    def __init__(self, answers):
        self.answers = answers

    def state(self, command='netstatus'):
        if command.split()[0] not in self.answers:
            raise RuntimeError('Command refused: ' + command)  # as an engine without that command answers
        return self.answers[command.split()[0]]


def bridge_with(party, temp):
    bridge = object.__new__(GameBridge)
    bridge.profile = ProfileStore(Path(temp) / 'profile.json')
    bridge.host = Channel(dict(
        dumpstate=dict(screen='in_game', leader=2, nearby=[],
                       party=[dict(id=2, name='TalkHost', tag='player', pos=[0, 0, 0], hp=20, maxhp=20)] + party),
        companionstate=dict(playedSeconds=120, module='tar_m02ac', moduleName='Taris', areaName='Upper City South')))
    bridge.guest = Channel(dict(netstatus=dict(module='tar_m02ac', sheet=dict(levelUp=False)),
                                coopdump=dict(controlled=340, objects=[dict(id=340, name='Dessa', pos=[1, 0, 0], hp=9, maxhp=9)])))
    return bridge


class WhoElseIsHere(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()

    def tearDown(self):
        self.temp.cleanup()

    def test_the_party_is_named_without_the_player_and_from_the_games_own_list(self):
        bridge = bridge_with([dict(id=7, name='Carth Onasi', tag='carth'), dict(id=9, name='', tag='bastila')], self.temp.name)
        context = bridge.observe()
        self.assertEqual(context['party_with_you'], ['Carth Onasi', 'bastila'])
        self.assertEqual(context['leader']['name'], 'TalkHost')

    def test_each_traveller_comes_with_the_id_a_gift_or_a_bout_is_aimed_by(self):
        """Seen 2026-11-16: with names alone, asked to give the other companion a medpac, one guessed an id and was
        refused, then handed it to the player."""
        bridge = bridge_with([dict(id=7, name='Carth Onasi', tag='carth')], self.temp.name)
        bridge.host.answers['netstatus'] = dict(partySeats=dict(present=[340, 341]), clients=[
            dict(name='Self', guest=dict(id=340)), dict(name='Renlessa', guest=dict(id=341)), dict(name='Lurker', guest=dict(id=5))])
        context = bridge.observe()
        self.assertEqual(context['travellers'], {'Carth Onasi': 7, 'Renlessa': 341})
        self.assertEqual(context['party_with_you'], ['Carth Onasi', 'Renlessa'])

    def test_the_other_companion_nearby_is_shown_as_hurt_as_the_game_has_them(self):
        """Seen 2026-11-17 on GPT-6 Luna: the other companion at 2 of 12 was called "unhurt", because the game's
        maxhp was dropped from what is nearby and how they look could not be told."""
        from kotor_player2.persona import seen_health
        bridge = bridge_with([], self.temp.name)
        bridge.host.answers['dumpstate']['nearby'] = [dict(id=341, name='Talnan', type='creature', pos=[2, 0, 0], hp=2, maxhp=12)]
        shown = seen_health(bridge.observe())
        self.assertEqual([(x['name'], x.get('looks')) for x in shown['nearby']], [('Talnan', 'badly hurt')])
        self.assertNotIn('"hp"', json.dumps(shown))

    def test_what_the_game_will_not_let_anyone_select_is_not_among_what_they_see(self):
        """Seen 2026-11-18 on Dantooine, gpt-oss-120b: "Around us I see a cutscene marker ... a transition abort
        object", the game's own unselectable placeables."""
        bridge = bridge_with([], self.temp.name)
        bridge.host.answers['dumpstate']['nearby'] = [
            dict(id=50, name='Cutscene', type='placeable', pos=[2, 0, 0], selectable=False),
            dict(id=51, name='Footlocker', type='placeable', pos=[3, 0, 0], selectable=True, hasInventory=True),
            dict(id=52, name='Door', type='door', pos=[4, 0, 0], selectable=False),
            dict(id=53, name='Sandral Droid', type='creature', pos=[5, 0, 0], selectable=False, hp=10, maxhp=10)]
        self.assertEqual([x['name'] for x in bridge.observe()['nearby']], ['Footlocker', 'Door', 'Sandral Droid'])

    def test_their_own_body_under_the_hosts_id_is_not_among_what_they_see(self):
        """Seen 2026-11-23 in the explorer on kotorhaiku at Taris: "Jukar" among what Jukar could see."""
        bridge = bridge_with([], self.temp.name)
        bridge.host.answers['dumpstate']['nearby'] = [
            dict(id=900, name='Dessa', type='creature', pos=[1.5, 0, 0], hp=9, maxhp=9),
            dict(id=901, name='Dessa', type='placeable', pos=[2, 0, 0]),
            dict(id=53, name='Black Vulkar', type='creature', pos=[3, 0, 0], hp=10, maxhp=10)]
        self.assertEqual([x['id'] for x in bridge.observe()['nearby']], [901, 53])

    def test_travelling_alone_the_list_is_empty(self):
        self.assertEqual(bridge_with([], self.temp.name).observe()['party_with_you'], [])

    def test_the_reply_is_shown_who_is_there_and_told_what_it_may_know_of_them(self):
        class Line:
            def open(line, request, timeout):
                line.payload = json.loads(request.data)
                answer = dict(reply='He flies well.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])
                return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(answer)))])).encode())
        line = Line()
        profile = dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[],
                       build=dict(class_name='scout', gender='female', skill_priority=[]), actual_build=None)
        Player2Client(GAME_ID, opener=line).decide(profile, 'What do you think of Carth?', dict(party_with_you=['Carth Onasi']))
        system = line.payload['messages'][0]['content']
        self.assertIn('"party_with_you": ["Carth Onasi"]', system)
        self.assertIn('You know of them only what you have seen and heard yourself', system)


class SomeoneTheyNeverMet(unittest.TestCase):
    """The free model once claimed a friendship with a name it was asked about. The record decides who is a stranger."""
    def test_the_reply_is_told_plainly_that_it_has_no_memory_of_them(self):
        from kotor_player2.persona import memory_briefing
        text = memory_briefing(dict(recent=[], recalled=[], strangers=['Mission Vao']))
        self.assertIn('Your memory holds nothing about anyone called Mission Vao.', text)
        self.assertIn('even if the question takes it for granted that you know them', text)
        self.assertNotIn('anyone called', memory_briefing(dict(recent=[], recalled=[], strangers=[])))

    def test_the_search_carries_the_strangers_to_the_reply(self):
        from kotor_player2.recall import remember_for
        from kotor_player2.record import Record
        temp = temp_dir()
        record = Record(Path(temp.name) / 'record.sqlite')
        try:
            record.append('party', 'Carth joined the party.', how='saw')
            plan = dict(skip=True, unknown=[], strangers=['Mission Vao'], queries=[], terms=[])
            self.assertEqual(remember_for(record, 'What do you think of Mission Vao?', 0, plan=plan)['strangers'], ['Mission Vao'])
            self.assertEqual(remember_for(record, 'Hello.', 0)['strangers'], [])
        finally:
            record.close()
            temp.cleanup()

    def test_the_rule_says_who_is_not_named_is_not_with_them(self):
        class Line:
            def open(line, request, timeout):
                line.payload = json.loads(request.data)
                answer = dict(reply='I do not know her.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])
                return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(answer)))])).encode())
        line = Line()
        profile = dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[],
                       build=dict(class_name='scout', gender='female', skill_priority=[]), actual_build=None)
        Player2Client(GAME_ID, opener=line).decide(profile, 'You and Mission get along?', dict(party_with_you=['Carth Onasi']))
        self.assertIn('Someone who is not named there is not travelling with you', line.payload['messages'][0]['content'])


if __name__ == '__main__':
    unittest.main()
