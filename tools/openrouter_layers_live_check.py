"""Live OpenRouter test for Wave 11/12 Layer Studio + gpt-oss-120b context-engineering fixes.

Works on BOTH:
  - GitHub Actions (`KOTOR_PLAYER2_BACKEND=openrouter` + repo secret `OPENROUTER_API_KEY`)
  - Local workstation (encrypted DPAPI `local/player2/locker.json` or `OPENROUTER_API_KEY` env var)

Exercises ~5 bounded OpenRouter calls inside an isolated temp spend ledger directory:
  1. `upkeep` layer (`effort='low'`) + `openrouter-spend.json` spend tracking
  2. `talk` layer with `turn_to_talk('Lisper')`, Trask in `party_with_you`, empty `Footlocker` omitted,
     and consistent male third-person / non-repeating `p2talk` option labels
  3. `story` layer (`companion_diary`) routing + structured prose generation
  4. `ping_id` placed before `reply` -> `ping_id in (71, 102)` with ZERO raw ID digits leaked into `reply`
  5. Per-layer invalid-model automatic fallback back to the default model
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_character_sheet import sheet  # noqa: E402

from kotor_player2 import backend, focus, openrouter_catalog, scout, talk  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402


def _cloned_route(base_route, *, layers=None, efforts=None, cap=2.0, run_root=None, default_model=None):
    return backend.Route(
        base_route.provider,
        chat_url=base_route.chat_url,
        embed_url=base_route.embed_url,
        health_url=base_route.health_url,
        auth=base_route.auth,
        key=base_route._key,
        model=base_route.model if default_model is None else default_model,
        name=base_route.name,
        no_key=base_route.no_key,
        layers=layers or {},
        efforts=efforts or {},
        usd_hour_cap=cap,
        root=str(run_root) if run_root else base_route.root,
    )


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--model', default=None, help='Override OpenRouter default model')
    args = parser.parse_args(argv)
    if args.model:
        os.environ['KOTOR_OPENROUTER_MODEL'] = args.model

    base = backend.active(ROOT)
    if base.provider != 'openrouter' or not base.has_key:
        print('[FAIL] OpenRouter backend and API key (env OPENROUTER_API_KEY or DPAPI locker) are required.', flush=True)
        return 1

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-openrouter-layers-live'
    run.mkdir(parents=True, exist_ok=True)
    key = json.loads((ROOT / 'local' / 'player2' / 'profile.json').read_text(encoding='utf-8'))['game_client_id']

    checks = []

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:420]}", flush=True)

    store = ProfileStore(run / 'profile.json')
    store.configure({'thoughts': True, 'reads_you': 'words'})
    seeded = sheet('Kellar')
    seeded['history'] = dict(
        summary='Held the boarding ramp during the last year of the Mandalorian Wars and never went home.',
        loss='His brother, lost when Telos was bombed.',
        secret='He left a wounded officer behind to save two privates and told no one.',
    )
    seeded['temperament'] = dict(
        seeded['temperament'],
        loyalty='To whoever is fighting beside him before any flag.',
    )
    seeded['opening'] = 'You pulled him out of the wreck, so he will see you to safety; after that he owes you nothing.'
    store.set_sheet(seeded)
    store.record_turn(
        '[Intro]',
        'Kellar here — former fleet marine off the Endar Spire.',
        [],
        build=dict(class_name='soldier', gender='male', skill_priority=['awareness', 'demolitions']),
    )
    store.mark_introduced()
    store.move_bond('trust', 10, 'Cleared the starboard breach.')
    prof = store.snapshot()

    base_model = base.model or 'openai/gpt-oss-120b'
    route = _cloned_route(
        base,
        layers=dict(upkeep=base_model, talk=base_model, story=base_model),
        efforts=dict(upkeep='low'),
        cap=2.0,
        run_root=run,
        default_model=base_model,
    )
    client = Player2Client(key, route=route, root=run)

    # 1. Upkeep routing + reasoning effort + 1h USD spend ledger recording
    resolved_upkeep = route.for_call('companion_reading')
    try:
        read_res = client.read_line('Kellar', 'Where is the security terminal on this deck?', places=['Endar Spire'])
        spend = openrouter_catalog.spend_summary(run)
        check(
            'upkeep layer routes with effort=low and records 1h USD spend ledger',
            resolved_upkeep['layer'] == 'upkeep'
            and resolved_upkeep['effort'] == 'low'
            and spend.get('calls', 0) >= 1
            and isinstance(read_res, dict),
            dict(model=client.last_model, attempt=read_res.get('attempt'), spend=spend.get('text')),
        )
    except Player2Error as err:
        check('upkeep layer routes with effort=low and records 1h USD spend ledger', False, str(err))

    # 2. Talk layer: partner-specific TURN_TO_TALK avoids greeting Trask, empty footlocker omitted, consistent male options
    ctx_talk = dict(
        connected=True,
        actions_allowed=True,
        fighting=False,
        module='end_m01aa',
        own=dict(id=340, name='Kellar', hp=30, maxhp=30, pos=[0.0, 0.0, 0.0]),
        leader=dict(id=2, name='Lisper', hp=30, maxhp=30, pos=[1.5, 0.0, 0.0]),
        party_with_you=['Lisper', 'Kellar', 'Trask'],
        nearby=[
            dict(id=85, name='Footlocker', type='placeable', empty=True, open=True, container=True, dist=2.0),
            dict(id=86, name='Plasteel cylinder', type='placeable', empty=False, open=False, container=True, dist=4.0),
        ],
    )
    mem_talk = dict(
        mode='full',
        recent=[
            'Arrived at Endar Spire - Command Module.',
            'Trask said: "To move towards the footlocker, hold down the right mouse button."',
        ],
        recalled=[],
        reading=dict(reading='Turning to partner Kellar to talk.', wants='', ask='none', attempt='ask',
                     clear='clear', claim=False, in_play=False, needs_memory=False, people=[]),
    )
    try:
        dec_talk = client.decide(prof, talk.turn_to_talk('Lisper'), ctx_talk, memory=mem_talk, talk=True)
        reply_low = (dec_talk.get('reply') or '').strip().lower()
        greeted_trask = bool(
            reply_low.startswith('trask')
            or re.match(r'^(?:hey|hi|hello|listen|wait)[, ]+trask\b', reply_low)
        )
        labels = [o.get('label', '') for o in (dec_talk.get('options') or [])]
        empty_suggested = any('footlocker' in lbl.lower() for lbl in labels)
        mixed_pronouns = any(
            re.search(r'\b(their|them)\b', lbl, re.I)
            and not ({w.strip(".,!?;:\"'").lower() for w in lbl.split()} & talk._PLURAL_OBJECTS)
            for lbl in labels
        )
        check(
            'turn_to_talk addresses partner cleanly instead of Trask',
            bool(reply_low) and not greeted_trask,
            dict(reply=dec_talk.get('reply'), model=client.last_model),
        )
        check(
            'p2talk options stay male-consistent and never suggest already-empty Footlocker',
            len(labels) >= 2 and not empty_suggested and not mixed_pronouns,
            dict(labels=labels),
        )
    except Player2Error as err:
        check('turn_to_talk addresses partner cleanly instead of Trask', False, str(err))
        check('p2talk options stay male-consistent and never suggest already-empty Footlocker', False, str(err))

    # 3. Story layer routing + diary entry
    resolved_story = route.for_call('companion_diary')
    try:
        diary = client.write_diary(
            prof,
            ['Kellar and Lisper fought past a Sith squad in the Endar Spire corridor.'],
            partner='Lisper',
            others=['Trask'],
        )
        check(
            'story layer routes companion_diary cleanly',
            resolved_story['layer'] == 'story' and bool(diary.get('title')) and bool(diary.get('entry')),
            dict(layer=resolved_story['layer'], title=diary.get('title'), model=client.last_model),
        )
    except Player2Error as err:
        check('story layer routes companion_diary cleanly', False, str(err))

    # 4. Conversational pointing with ping_id before reply -> zero raw ID digits leaked into speech
    ctx_ping = dict(
        connected=True,
        actions_allowed=True,
        fighting=False,
        module='tar_m10aa',
        own=dict(id=340, name='Kellar', hp=30, maxhp=30, pos=[0.0, 0.0, 0.0]),
        leader=dict(id=2, name='Lisper', hp=30, maxhp=30, pos=[1.5, 0.0, 0.0]),
        _focus={'nearby'},
        nearby=[
            dict(id=102, name='Minor Frag Mine', type='trigger', trap=True, dist=4.2, hostile=False),
            dict(id=71, name='Security Terminal', type='placeable', dist=6.5, hostile=False),
        ],
    )
    mem_ping = dict(
        mode='full',
        recent=[],
        recalled=[],
        reading=dict(reading='Asking where the terminal is and whether any hazards are nearby.', wants='',
                     ask='none', attempt='ask', clear='clear', claim=False, in_play=False, needs_memory=False, people=[]),
    )
    try:
        dec_ping = client.decide(
            prof,
            'Where is the security terminal, and is there anything dangerous on the floor?',
            ctx_ping,
            memory=mem_ping,
        )
        pinged = dec_ping.get('ping_id')
        reply_ping = dec_ping.get('reply') or ''
        leaked = scout.leaked_observed_id(reply_ping, ctx_ping)
        check(
            'ping_id before reply marks terminal/mine with zero numeric ID leaks',
            pinged in (71, 102) and leaked is None and '71' not in reply_ping and '102' not in reply_ping,
            dict(ping_id=pinged, leaked=leaked, reply=reply_ping, model=client.last_model),
        )
    except Player2Error as err:
        check('ping_id before reply marks terminal/mine with zero numeric ID leaks', False, str(err))

    # 5. Per-layer bad model automatically falls back to default model
    fb_route = _cloned_route(
        base,
        layers=dict(upkeep='invalid/nonexistent-model-xyz'),
        cap=2.0,
        run_root=run,
        default_model=base_model,
    )
    fb_client = Player2Client(key, route=fb_route, root=run)
    try:
        fb_res = fb_client.read_line('Kellar', 'Hold that door shut.')
        check(
            'invalid layer override falls back automatically to default model',
            isinstance(fb_res, dict) and bool(fb_client.last_model),
            dict(fallback_model=fb_client.last_model, attempt=fb_res.get('attempt')),
        )
    except Player2Error as err:
        check('invalid layer override falls back automatically to default model', False, str(err))

    report = dict(
        run=str(run),
        default_model=base_model,
        spend=openrouter_catalog.spend_summary(run),
        checks=checks,
    )
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'openrouter_layers_live_check: {passed}/{len(checks)} passed -> {run / "report.json"}', flush=True)
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
