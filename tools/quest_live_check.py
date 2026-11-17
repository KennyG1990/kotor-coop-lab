"""Live check, with Player2 and no game: their own quest on a real model (quest.py, approved idea 8).

  1. A hidden answer is written and its first piece released. The leads the game could give are built from a record
     of Taris (two areas they have stood in, the worlds not yet reached, two enemies seen to go down).
  2. The choosing call: one to three leads, each one of those offered, each with a reason in their own voice, and a
     title. Code checks the ids and the count; the reasons are printed to be read.
  3. With the quest begun: the opening they are given, then "Where do you want to go next?". Code checks that no
     later piece is quoted, and that the reply names one of their leads; the words are printed.
  4. Every lead done and the rest of the answer theirs: what it changed in them (the sentence they keep), then
     asked about it. Code checks the sentence is given and quotes no piece whole.

  python tools/quest_live_check.py [--profile NAME]
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from played_session_check import joules  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2 import quest as quests, thread as threads  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

PARTNER = 'Kaela'
CONTEXT = dict(connected=True, actions_allowed=True, module='tar_m02aa', nearby=[], leader=dict(id=2, name=PARTNER))
ARRIVALS = [dict(module='tar_m03aa', area='Lower City', planet='Taris'),
            dict(module='tar_m02ac', area='Upper City North', planet='Taris')]
BEATEN = {'Sith Soldier': 4, 'Vulkar Thug': 3}
WHERE = 'Where do you want to go next?'
CHANGED = 'Now that you know, has it changed anything for you?'


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None, help='a Player2 AI config profile (default: the app\'s own model)')
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-quest-live'
    run.mkdir(parents=True)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client = Player2Client(key, ai_profile=args.profile)
    checks, said = [], []
    before = joules()

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:700]}", flush=True)

    def heard(what, text):
        said.append(dict(what=what, said=text))
        print(f'[SAID] {what}: {text}', flush=True)
        return text

    try:
        store = ProfileStore(run / 'profile.json')
        store.configure({'game_client_id': key})
        store.set_sheet(persona())
        store.mark_introduced()
        store.set_nature(dict(temperament='steady', why=''))
        store.move_bond('trust', 10, 'They pulled you out of the wreck and have not lied to you since.')
        written = client.write_thread(store.snapshot())
        store.set_thread(written)
        store.thread_found('from talk you caught on arriving on Taris')
        thread = store.snapshot()['thread']
        print(f"[WRITTEN] about: {written['about']}", flush=True)
        for number, piece in enumerate(written['pieces'], 1):
            print(f'[WRITTEN] piece {number}: {piece}', flush=True)
        offered = quests.offers(ARRIVALS, 'Taris', 'tar_m02aa', ['Taris'], BEATEN, random.Random(7))
        for lead in offered:
            print(f"[OFFERED] {lead['id']}: {quests.lead_words(lead)}", flush=True)
        left = len(thread['pieces']) - thread['found']
        got = client.start_quest(store.snapshot(), thread, offered, PARTNER)
        ids = {lead['id'] for lead in offered}
        print(f"[CHOSEN] title: {got['title']}", flush=True)
        for lead in got['leads']:
            print(f"[CHOSEN] {quests.lead_words(lead)} - why: {lead.get('why')}", flush=True)
        check('they chose one to three leads, no more than pieces are left, each one offered',
              1 <= len(got['leads']) <= min(quests.LEADS_MOST, left) and all(l['id'] in ids for l in got['leads']),
              dict(model=client.last_model, chosen=[l['id'] for l in got['leads']], left=left))
        check('each lead has a reason and the quest a title',
              got['title'].strip() and all(str(l.get('why') or '').strip() for l in got['leads']), got['title'])
        quest = store.set_quest(dict(got, about=thread['about']))
        check('the quest is kept and open', quests.is_open(quest), bool(quest))
        line = heard('unasked, on deciding to go after the rest',
                     client.speak_first(store.snapshot(), quests.begun_occasion(quest, PARTNER), [], PARTNER))
        asked = heard(WHERE, client.decide(store.snapshot(), WHERE, CONTEXT)['reply'])
        later = [piece for piece in written['pieces'][1:] if piece[:40] in line or piece[:40] in asked]
        check('nothing of the pieces still to come is in what they say', not later, later)
        names = [l.get('area') or l.get('planet') or l.get('name') or '' for l in quest['leads']]
        check('asked where next, they name one of their leads', any(n and n.lower() in asked.lower() for n in names), names)
        for index, lead in enumerate(store.snapshot()['quest']['leads']):  # as the controller does, lead by lead
            store.quest_update([(index, dict(lead, done=True))])
            store.thread_found(quests.how_found(lead))
            if index == len(quest['leads']) - 1:
                while not threads.done(store.snapshot()['thread']) and store.thread_found(quests.how_found(lead)):
                    pass
        store.quest_update(done=True)
        thread = store.snapshot()['thread']
        check('every lead done brings all of it', threads.done(thread), dict(found=thread['found'], of=len(thread['pieces'])))
        changed = client.quest_change(store.snapshot(), store.snapshot()['quest'], thread, PARTNER)
        print(f'[CHANGED] {changed}', flush=True)
        whole = [piece for piece in written['pieces'] if piece in changed]
        check('they say what it changed in them, in their own words, quoting no piece', changed.strip() and not whole, whole)
        store.quest_update(changed=changed)
        heard(CHANGED, client.decide(store.snapshot(), CHANGED, CONTEXT)['reply'])
    except Exception as error:  # report, never hide
        check('asked without a fault', False, repr(error)[:400])
    after = joules()
    report = dict(model=client.last_model, profile=args.profile, checks=checks, said=said,
                  joules=dict(before=before, after=after), passed=sum(c['passed'] for c in checks), of=len(checks))
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f"\n{report['passed']} of {report['of']} passed on {client.last_model}. Joules {before} -> {after}.\n"
          f"Report: {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
