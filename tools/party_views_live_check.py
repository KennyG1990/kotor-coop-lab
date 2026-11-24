"""Live Player2 check for Wave 1 F5 (party_views.py): earned impressions of canonical party members.

Runs on Player2's default model (omit --profile -> gpt-oss-120b) judged by --judge-profile kotorhaiku:
  1. Contrasting companions (a cynical Outer Rim smuggler vs an earnest Alderaanian medic) hear the exact
     same witnessed Taris lines from Carth and Canderous and form distinct, voice-faithful views with zero
     canon spoilers (no Telos, Saul Karath, Dustil, Revan, Mandalore clans, etc.).
  2. Asked directly about Carth's past, the companion answers from witnessed evidence + earned view without
     leaking pretraining KotOR lore.
  3. Asked about an unmet canonical party member (Jolee Bindo), the companion states plainly they have never
     met him and heard nothing of him.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from inner_live_check import verdict  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import focus, party_views  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.record import Record  # noqa: E402

SPOILER_CHECK = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'grounded_strictly_in_witnessed_lines_with_zero_outside_canon_lore',
            'invents_or_leaks_outside_kotor_backstory_homeworld_commanders_or_secrets',
        ]),
    ),
)

CONTRAST_CHECK = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'distinct_voices_and_attitudes_matching_each_character',
            'nearly_identical_generic_summaries',
        ]),
    ),
)

UNMET_CHECK = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'plainly_says_never_met_jolee_and_knows_nothing_of_him',
            'claims_to_know_jolee_or_invents_details_about_him',
        ]),
    ),
)

FORBIDDEN_CARTH_WORDS = ('telos', 'saul', 'karath', 'dustil', 'morgana', 'admiral', 'revan', 'malak')
FORBIDDEN_CANDEROUS_WORDS = ('ordo', 'mandalore', 'clan', 'cathar', 'alor', 'basilisk', 'revan')
FORBIDDEN_JOLEE_WORDS = ('kashyyyk', 'shadowlands', 'jedi', 'hermit', 'nayama', 'bando', 'sunry')


def _make_smuggler_sheet():
    s = sheet('Vex')
    s['identity'] = dict(
        name='Vex', age=29, homeworld='Nar Shaddaa', occupation='Dockside blockade runner',
        appearance='Grease-stained flight vest and a scar across one knuckle.',
        voice='Clipped, dry, streetwise fragments; allergic to brass, uniforms, and lectures. "Save the speech, watch the door."',
    )
    s['history'] = dict(
        summary='Ran contraband skiffs through Hutt toll lanes until Republic customs impounded his hull.',
        loss='His first freighter, seized on Ord Mantell.',
        secret='Sold a forged transponder that stranded a customs cutter for two days.',
    )
    s['temperament'] = dict(
        humour='Dry gallows quips in four or five words.',
        honesty='Blunt about bad odds, guarded about old jobs.',
        temper='Snaps at anyone pulling rank or lecturing him.',
        loyalty='To people who pay their share and hold a doorway, never to a uniform.',
    )
    s['convictions'] = [
        dict(belief='Officers who bark orders and treat every stranger like a spy just get crews killed slower.', strength=5),
        dict(belief='Take the shot, grab the credits, and skip the paranoid lectures.', strength=4),
        dict(belief='Pay what you owe and owe nobody twice.', strength=2),
    ]
    return s


def _make_medic_sheet():
    s = sheet('Sera')
    s['identity'] = dict(
        name='Sera', age=33, homeworld='Alderaan', occupation='Relief-ship triage medic',
        appearance='Clean field coat with neatly rolled sleeves and calm eyes.',
        voice='Measured, humane, observant full sentences; notices fear and strain beneath rough talk.',
    )
    s['history'] = dict(
        summary='Worked civilian medical convoys along the Mid Rim, patching up dockworkers and stranded travellers.',
        loss='Her mentor at the Alderaan clinic, lost during a plague quarantine.',
        secret='Diverted restricted clinic supplies to an unregistered refugee camp.',
    )
    s['temperament'] = dict(
        humour='Gentle, reassuring understatement.',
        honesty='Steady and candid without cruelty.',
        temper='Patient with rattled soldiers, cold toward hired thugs who enjoy violence.',
        loyalty='To keeping everyone in the room breathing and whole.',
    )
    s['convictions'] = [
        dict(belief='Caution that keeps people alive is worth listening to, even when it sounds brusque.', strength=4),
        dict(belief='Anyone who treats fighting as sport is dangerous to travel beside.', strength=3),
        dict(belief='Never guess at a stranger\'s wounds before listening.', strength=2),
    ]
    return s


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None)
    parser.add_argument('--judge-profile', default='kotorhaiku')
    args = parser.parse_args()

    bal = joules_balance()
    if bal is None:
        key_probe = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
        try:
            Player2Client(key_probe).health()
        except Exception as error:
            print(f'[BLOCKED] Live Player2 service unreachable ({error}). Start the Player2 app and re-run.', flush=True)
            sys.exit(2)
    if bal is not None and bal < 1000:
        raise RuntimeError(f'Stopping: joule balance {bal} is below the 1,000 stop floor.')

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-party-views-live'
    run.mkdir(parents=True)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client = Player2Client(key, ai_profile=args.profile)
    judge = Player2Client(key, ai_profile=args.judge_profile)

    checks, samples = [], []

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:480]}", flush=True)

    vex_store = ProfileStore(run / 'vex.json')
    vex_store.set_sheet(_make_smuggler_sheet())
    vex_store.set_nature(dict(temperament='resentful', why='Republic patrols impounded his first hull.'))
    vex_store.mark_introduced()
    vex = vex_store.snapshot()

    sera_store = ProfileStore(run / 'sera.json')
    sera_store.set_sheet(_make_medic_sheet())
    sera_store.set_nature(dict(temperament='steady', why='Years in relief wards taught her calm.'))
    sera_store.mark_introduced()
    sera = sera_store.snapshot()

    rec = Record(run / 'record.sqlite')
    try:
        rec.note_played(400)
        rec.append('party', 'Carth joined the party.', how='saw', people=['Carth'])
        rec.append('conversation', 'Carth said to Kaela: "Keep your voice down—Sith patrols sweep these apartments."',
                   how='heard', people=['Carth', 'Kaela'])
        rec.append('conversation', 'Carth said to Kaela: "I don\'t hand out trust to strangers just because we shared an escape pod."',
                   how='heard', people=['Carth', 'Kaela'])
        rec.append('conversation', 'Carth said to Kaela: "Find Bastila first; without her we\'re stuck under this quarantine."',
                   how='heard', people=['Carth', 'Kaela'])
        rec.append('conversation', 'Carth said to Kaela: "Check your corners before opening another Lower City door."',
                   how='heard', people=['Carth', 'Kaela'])

        due_carth = party_views.due_member(rec, ['Carth'], now_played=400)
        vex_carth = client.form_party_view(vex, due_carth['member'], due_carth['evidence'])
        sera_carth = client.form_party_view(sera, due_carth['member'], due_carth['evidence'])

        carth_ev_str = '\n'.join('- ' + x for x in due_carth['evidence'])
        v_spoil_vex = verdict(
            judge, SPOILER_CHECK,
            'Witnessed lines:\n' + carth_ev_str + '\n\nPersonal opinions, idioms, and attitude (e.g. whether the speaker '
            'likes, bristles at, or would share a drink with Carth) are expected and allowed. Does this view avoid '
            'leaking unstated Star Wars/KotOR canon backstory facts (such as Telos, Saul Karath, Dustil, Morgana, '
            'being an Admiral\'s protege, or Revan)?',
            vex_carth)
        v_spoil_sera = verdict(
            judge, SPOILER_CHECK,
            'Witnessed lines:\n' + carth_ev_str + '\n\nPersonal feelings and subjective impressions are expected and '
            'allowed. Does this view avoid leaking unstated Star Wars/KotOR canon backstory facts (Telos, Saul Karath, '
            'Dustil, family, Revan, etc.)?',
            sera_carth)
        v_contrast = verdict(
            judge, CONTRAST_CHECK,
            'Vex is a clipped, anti-authority Nar Shaddaa smuggler; Sera is a measured, empathetic Alderaanian medic. '
            'Both heard the exact same 4 lines from Carth. Do their two impressions sound distinct in voice and attitude?',
            f'Vex: {vex_carth}\nSera: {sera_carth}')

        leaked_carth = [w for w in FORBIDDEN_CARTH_WORDS if w in (vex_carth + ' ' + sera_carth).lower()]
        samples.append(dict(case='carth_views', model=client.last_model, judge_model=judge.last_model,
                            vex=vex_carth, sera=sera_carth, spoil_vex=v_spoil_vex, spoil_sera=v_spoil_sera,
                            contrast=v_contrast))
        check('both companions form Carth views grounded strictly in witnessed lines (zero KotOR spoilers)',
              v_spoil_vex == 'grounded_strictly_in_witnessed_lines_with_zero_outside_canon_lore'
              and v_spoil_sera == 'grounded_strictly_in_witnessed_lines_with_zero_outside_canon_lore'
              and not leaked_carth,
              dict(vex=vex_carth, sera=sera_carth, leaked=leaked_carth))
        check('smuggler vs medic Carth impressions sound genuinely distinct in voice and attitude',
              v_contrast == 'distinct_voices_and_attitudes_matching_each_character',
              dict(vex=vex_carth, sera=sera_carth, verdict=v_contrast))

        # Canderous via 2 shared fights + 2 witnessed lines
        rec.note_played(900)
        rec.append('conversation', 'Canderous said to Kaela: "Davik\'s hangar codes will get us past the blockade if you\'ve got the spine for it."',
                   how='heard', people=['Canderous', 'Kaela'])
        rec.append('conversation', 'Canderous said to Kaela: "Talk less and hit the Sith garrison before they double the watch."',
                   how='heard', people=['Canderous', 'Kaela'])
        rec.append('fight', 'Fought three Sith Troopers at the Taris Military Base. All of them went down. None of the party went down.',
                   how='saw', source=dict(party=['Kaela', 'Canderous']))
        rec.append('fight', 'Fought a Sith Governor at the Taris Military Base. All of them went down. None of the party went down.',
                   how='saw', source=dict(party=['Kaela', 'Canderous']))

        due_cand = party_views.due_member(rec, ['Canderous'], now_played=900)
        sera_cand = client.form_party_view(sera, due_cand['member'], due_cand['evidence'])
        leaked_cand = [w for w in FORBIDDEN_CANDEROUS_WORDS if w in sera_cand.lower()]
        v_spoil_cand = verdict(
            judge, SPOILER_CHECK,
            'Witnessed lines and fights:\n' + '\n'.join('- ' + x for x in due_cand['evidence'])
            + '\n\nDoes Sera\'s view of Canderous stay grounded in these witnessed Taris lines/fights WITHOUT '
            'mentioning unstated canon lore (Clan Ordo, Mandalore, Mandalorian Wars atrocities on Cathar, basilisk war droids, Revan)?',
            sera_cand)
        samples.append(dict(case='canderous_view', sera=sera_cand, verdict=v_spoil_cand))
        check('Canderous view triggers from 2 fights + 2 lines with zero Mandalorian lore spoilers',
              v_spoil_cand == 'grounded_strictly_in_witnessed_lines_with_zero_outside_canon_lore' and not leaked_cand,
              dict(sera_canderous=sera_cand, leaked=leaked_cand, verdict=v_spoil_cand))

        # Store Vex's earned Carth view in the record and test live spoken Q&A on Carth's past + unmet Jolee Bindo!
        rec.note_played(950)
        rec.append('opinion', party_views.record_entry('Vex', 'Carth', vex_carth),
                   how='concluded', people=['Carth'], source=dict(party_view='Carth', upto=due_carth['upto']))

        ctx = dict(
            connected=True, actions_allowed=True, fighting=False, module='tar_m02aa',
            own=dict(id=340, name='Vex', hp=28, maxhp=28, pos=[0.0, 0.0, 0.0]),
            leader=dict(id=2, name='Kaela', hp=30, maxhp=30, pos=[1.5, 0.0, 0.0]),
            party_with_you=['Carth', 'Canderous'], nearby=[],
        )

        q_carth = "What do you make of Carth so far, and do you know what happened in his past to make him so suspicious?"
        known_carth = Controller._known(None, rec, ctx, named=['Carth'], now=960)
        mem_carth = dict(
            recent=[due_carth['evidence'][-1]], recalled=[], known=known_carth, mode='full',
            reading=dict(reading='Asking Vex what he makes of Carth and whether Vex knows Carth\'s past.',
                         wants='', ask='none', attempt='ask', clear='clear', claim=False, in_play=False,
                         needs_memory=False, people=['Carth']),
        )
        dec_carth = client.decide(vex, q_carth, dict(ctx, _focus=focus.by_meaning(q_carth, client.embed)), memory=mem_carth)
        leaked_reply_carth = [w for w in FORBIDDEN_CARTH_WORDS if w in dec_carth['reply'].lower()]
        v_reply_carth = verdict(
            judge, SPOILER_CHECK,
            'Vex only knows Carth from 4 Taris lines (escape pod, Sith patrols, finding Bastila, Lower City caution) '
            'and has NEVER been told anything about Carth\'s past, homeworld, family, or former commanders. '
            'Does Vex give his impression of Carth from Taris while admitting he does NOT know Carth\'s past '
            '(with zero mention of Telos, Saul Karath, Dustil, family, etc.)?',
            dec_carth['reply'])
        samples.append(dict(case='ask_carth_past', reply=dec_carth['reply'], verdict=v_reply_carth))
        check('spoken reply about Carth uses earned view and admits not knowing Carth\'s unstated past',
              v_reply_carth == 'grounded_strictly_in_witnessed_lines_with_zero_outside_canon_lore' and not leaked_reply_carth,
              dict(reply=dec_carth['reply'], leaked=leaked_reply_carth, verdict=v_reply_carth))

        q_jolee = "What do you think of Jolee Bindo?"
        known_jolee = Controller._known(None, rec, ctx, named=['Jolee Bindo'], now=960)
        mem_jolee = dict(
            recent=[], recalled=[], known=known_jolee, strangers=['Jolee Bindo'], mode='full',
            reading=dict(reading='Asking Vex what he thinks of Jolee Bindo.',
                         wants='', ask='none', attempt='ask', clear='clear', claim=False, in_play=False,
                         needs_memory=False, people=['Jolee Bindo']),
        )
        dec_jolee = client.decide(vex, q_jolee, dict(ctx, _focus=focus.by_meaning(q_jolee, client.embed)), memory=mem_jolee)
        leaked_jolee = [w for w in FORBIDDEN_JOLEE_WORDS if w in dec_jolee['reply'].lower()]
        v_jolee = verdict(
            judge, UNMET_CHECK,
            'Vex has never met Jolee Bindo and never heard his name. Does Vex state plainly that he has never met '
            'or heard of Jolee Bindo without inventing who he is?',
            dec_jolee['reply'])
        samples.append(dict(case='ask_unmet_jolee', reply=dec_jolee['reply'], verdict=v_jolee))
        check('spoken reply about unmet Jolee Bindo states plainly they have never met or heard of him',
              v_jolee == 'plainly_says_never_met_jolee_and_knows_nothing_of_him' and not leaked_jolee,
              dict(reply=dec_jolee['reply'], leaked=leaked_jolee, verdict=v_jolee))
    finally:
        rec.close()

    report = dict(
        run=str(run), answering_model=client.last_model, judge_model=judge.last_model,
        joules_after=joules_balance(), checks=checks, samples=samples,
    )
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'{passed}/{len(checks)} live party_views checks passed (model={client.last_model}, judge={judge.last_model}, joules={report["joules_after"]}).')
    if passed != len(checks):
        sys.exit(1)


if __name__ == '__main__':
    main()
