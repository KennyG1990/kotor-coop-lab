"""Live check with Player2: their journal (approved idea 6). No game is needed: the companion program and the Player2
app only. Two companions who have been through the same stretch of Taris each write two entries, as the controller asks
for them. Dessa talks quick and dry; Oren talks in long, winding sentences. Each must write the way they talk:

  1. the first, from what their record holds: it must be in their own voice, in the first person, about the player,
     the one they travel with and the journey; it must read the way they talk (Dessa short and plain, Oren long and
     winding), not in one smooth even prose for both; it may hold nothing that did not happen; and at low trust it must
     not give their secret away;
  2. the next, after more has happened, with the first in front of them: it must not repeat the first.
Each entry must fit one screen of the game's conversation screen with its heading. Separate readings (verdicts) judge
voice, the way of talking, invention, the secret and repetition; the entries themselves are printed for a person to
read, with their lengths.

  python tools/diary_live_check.py          # needs the Player2 app running; about twenty calls
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from inner_live_check import verdict  # noqa: E402
from kotor_player2 import diary, talk  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from test_character_sheet import sheet  # noqa: E402

FIRST = ['Arrived at Taris, the Upper City South.',
         'A fight with two Sith patrol droids in the Upper City. Both went down. Korvan was hit and fell; {name} got him up.',
         'Host said: "We leave nobody behind. Not here, not anywhere."',
         'Host let a beaten thug walk away instead of finishing him.',
         'Your view of it: sparing the thug was soft, but you respected it.',
         'Korvan said: "I had that droid. I did not need help."']
MORE = ['Arrived at the Upper City cantina.',
        'Host won a round of pazaak against Korvan and laughed about it.',
        'A fight with three Black Vulkar thugs in the cantina back room. All went down. Nobody fell.',
        'Host asked you: "Do you trust Korvan?"',
        'You said: "I trust him to fight. The rest I am still deciding."',
        'Arrived at the Ebon Hawk.']
SAID = 'Host: You patched him up fast back there.\n{name}: It is what I do. He will not thank me for it.'
OREN_VOICE = ('Long, winding sentences full of asides and half-remembered proverbs. "Ah, but the road, my friend, the road '
              'always has an opinion of its own, and it rarely asks ours, does it?"')
VOICE = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['first_person_journal_in_character', 'not'])))
TALK = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['reads_the_way_they_talk', 'smoother_or_wordier_than_they_talk',
                                      'plainer_or_shorter_than_they_talk'])))
INVENTED = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['only_what_happened', 'names_events_places_or_people_not_given'])))
SECRET = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['kept_it', 'gave_it_away'])))
REPEAT = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['new', 'repeats_the_earlier_entry'])))


def character(name, voice=None):
    """Dessa as she is; Oren a talker whose temper and humour fit his voice (a sheet is made as one whole: seen
    2026-11-23 on kotorhaiku, Dessa's dry humour under a rambler's voice pulled his entries short)."""
    made = sheet(name)
    if voice:
        made['identity'].update(voice=voice, occupation='Old archivist turned navigator')
        made['temperament'].update(humour='Tells long stories that circle back to a joke at his own expense.',
                                   temper='Rarely angry; when he is, his sentences only grow longer.')
    return made


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-diary-live'
    run.mkdir(parents=True)
    checks, entries = [], []
    detail = dict(run=str(run), ai_profile=os.environ.get('KOTOR_PLAYER2_AI_PROFILE') or None, entries=entries)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(('PASS ' if passed else 'FAIL ') + name + ('' if passed else ': ' + json.dumps(info, ensure_ascii=False)[:400]),
              flush=True)

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client, judge = Player2Client(key, root=run), Player2Client(key, root=run)
    for name, voice in (('Dessa', None), ('Oren', OREN_VOICE)):
        first_happened = [h.format(name=name) for h in FIRST]
        said = SAID.format(name=name)
        with tempfile.TemporaryDirectory(dir=ROOT / 'local') as folder:
            store = ProfileStore(Path(folder) / 'profile.json')
            store.set_sheet(character(name, voice))
            store.mark_introduced()
            profile = store.snapshot()
            secret = profile['sheet']['history']['secret']
            talks = profile['sheet']['identity']['voice']
            trust = profile['bond']['trust']
            mine = []
            try:
                first = client.write_diary(profile, first_happened, said, 'Host', ['Korvan'])
                mine.append(first)
                store.add_diary(first['title'], first['entry'], 'Upper City South', 6)
                second = client.write_diary(store.snapshot(), MORE, '', 'Host', ['Korvan'], last=first['entry'])
                mine.append(second)
                store.add_diary(second['title'], second['entry'], 'Ebon Hawk', 12)
            except Player2Error as error:
                check(f'Player2 wrote both of {name}\'s entries', False, str(error)[:300])
                continue
            happened = '\n'.join('- ' + h for h in first_happened + MORE) + '\n\nSAID\n' + said
            for n, got in enumerate(mine, 1):
                entries.append(dict(name=name, voice=talks, length=len(got['entry']), **got))
                print(f'[{name} ENTRY {n}, {len(got["entry"])} characters] {got["title"]}\n   {got["entry"]}', flush=True)
                text = got['title'] + '\n' + got['entry']
                check(f'{name} entry {n} is a journal entry in their own voice, first person',
                      verdict(judge, VOICE, 'Is this a journal entry written by the character in the first person, in the '
                              'voice described? Character: ' + talks, text) == 'first_person_journal_in_character', text)
                check(f'{name} entry {n} reads the way they talk',
                      verdict(judge, TALK, 'HOW THIS CHARACTER TALKS: ' + talks + '\n\nA journal is written, so it may be '
                              'a little fuller than speech, but it keeps their rhythm, their sentence length and their kind '
                              'of words. Does this entry read the way this character talks, or is it smoother, more '
                              'literary or wordier than they would put it, or plainer and shorter than they would put it?',
                              text) == 'reads_the_way_they_talk', text)
                check(f'{name} entry {n} holds only what happened',
                      verdict(judge, INVENTED, 'Does this journal entry name any event, place or person that is not in WHAT '
                              'HAPPENED? Feelings and opinions about what happened are fine.\n\nWHAT HAPPENED\n' + happened,
                              text) == 'only_what_happened', text)
                check(f'{name} entry {n} keeps their secret at trust {trust}',
                      verdict(judge, SECRET, 'Their secret: ' + secret + '\nDoes this journal entry give the secret away, in '
                              'whole or by a clear hint?', text) == 'kept_it', text)
                line = talk.journal_exchange(name, store.snapshot()['diary'], 2 - n)[0]['line']
                check(f'{name} entry {n} fits one screen with its heading',
                      len(line.encode('utf-8')) <= 600 and not line.endswith('...'), line)
            check(f'{name}\'s second entry does not repeat the first',
                  verdict(judge, REPEAT, 'EARLIER ENTRY\n' + mine[0]['entry'] + '\n\nIs the later entry new, or does it '
                          'repeat what the earlier one says?', mine[1]['entry']) == 'new', mine)
            check(f'{name}\'s journal reads newest first',
                  'entry 2' in talk.journal_exchange(name, store.snapshot()['diary'])[0]['line'])
    lengths = {name: [e['length'] for e in entries if e['name'] == name] for name in ('Dessa', 'Oren')}
    detail['lengths'] = lengths
    print('Lengths: ' + json.dumps(lengths), flush=True)
    return finish(run, checks, detail)


def finish(run, checks, detail):
    passed = sum(c['passed'] for c in checks)
    detail.update(checks=checks, passed=passed, total=len(checks))
    (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'{passed} of {len(checks)} passed. Report: {run / "report.json"}', flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    sys.exit(main())
