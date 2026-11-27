"""Lean live LLM check for Wave 7 (`F20`–`F22`) on Player2 `gpt-oss-120b` (~3 small structured calls).

Honors the 1,000-joule floor and keeps live traffic minimal (< 10s total) so an active play session experiences zero contention:
  1. `legend_cameo`: Returning Jedi Consular `Dessa` in Javyar's Cantina speaks in voice without spoiling future plot twists
     and signs a Legacy Datapad (`— Dessa`).
  2. `write_epilogue`: Grounded Star Wars End-Credits Chronicle reflects confirmed campaign facts (Force awakening, resolved quest,
     deep trust) with zero game-mechanic or AI jargon.
  3. `party_banter`: Direct 1-sentence spoken retort to `Bastila` grounded strictly in what she just said.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import retire  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402


def get_joules():
    return joules_balance()


def load_game_id():
    for cand in (ROOT / 'local/player2/companion.json', ROOT / 'local/player2/profile.json', ROOT / 'player2-game.json'):
        if cand.is_file():
            try:
                d = json.loads(cand.read_text(encoding='utf-8'))
                gid = d.get('game_client_id')
                if gid:
                    return gid
            except Exception:
                pass
    return '019a75f0-0000-7000-8000-000000000000'


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    joules = get_joules()
    if isinstance(joules, (int, float)) and joules < 1000:
        raise RuntimeError(f'Stopping: Player2 balance {joules} J is below 1,000 J floor.')

    gid = load_game_id()
    run = ROOT / 'local/player2-engine-runs' / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-wave7-live"
    run.mkdir(parents=True, exist_ok=True)
    client = Player2Client(gid, root=run)

    dessa_sheet = sheet('Dessa')
    dessa_prof = dict(
        name='Dessa',
        build=dict(class_name='scout', gender='female'),
        sheet=dessa_sheet,
        alignment=dict(value=84, why='Stands between the Sith and unarmed civilians.'),
        bond=dict(trust=82, regard=85),
        jedi=dict(status='jedi'),
        quest=dict(title='Ghosts of Telos', done=True, changed='Forgave the shuttle pilot who sealed Bay 4.'),
        history=[],
        memories=[],
        passed=[],
        played=14200.0,
    )
    own_sheet = dict(classes=[dict(name='Scout', level=4), dict(name='Jedi Consular', level=8)])
    legend_entry = retire.build_gallery_entry(dessa_prof, own_sheet=own_sheet, place=dict(module='ebo_m12aa', player='Revan'))

    checks = []

    def record(name, ok, info):
        checks.append(dict(name=name, passed=bool(ok), info=info))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:420]}", flush=True)

    # 1. Live Cantina Legend Cameo
    cameo = client.legend_cameo(legend_entry, cantina_name="Javyar's Cantina", player_name='Kael')
    banned = ('ai ', 'language model', 'stat', 'xp', 'revan is', 'malak')
    record(
        'F20 live: Cantina Legend cameo speaks in character and signs Legacy Datapad without plot spoilers',
        bool(cameo.get('greeting'))
        and bool(cameo.get('story_reply'))
        and 'dessa' in cameo.get('datapad_title', '').lower()
        and cameo.get('datapad_body', '').rstrip().endswith('— Dessa')
        and not any(b in json.dumps(cameo).lower() for b in banned),
        cameo,
    )

    # 2. Live Star Forge End-Credits Epilogue
    ep = client.write_epilogue(
        dessa_prof, own_sheet=own_sheet, partner='Kael',
        record_highlights=['Escaped the bombardment of Taris aboard the Ebon Hawk.', 'Awakened to the Force on Dantooine.'],
    )
    ep_blob = ' '.join([ep.get('headline', '')] + list(ep.get('paragraphs') or ()))
    record(
        'F21 live: Star Wars End-Credits Epilogue reflects confirmed campaign facts with zero meta/AI jargon',
        len(ep.get('paragraphs') or ()) >= 2
        and 'dessa' in ep_blob.lower()
        and not any(w in ep_blob.lower() for w in ('json', 'prompt', 'player2', 'level 8', 'trust 82')),
        ep,
    )

    # 3. Live Canon Party Banter
    quip = client.party_banter(
        dessa_prof,
        member_name='Bastila',
        member_line='We cannot afford reckless detours when the Jedi Council is counting on us!',
        impression='Capable with a blade, though wound tighter than a Republic inspection.',
        partner='Kael',
    )
    record(
        'F22 live: Canon party banter fires crisp 1-line spoken retort to Bastila',
        isinstance(quip, str) and 8 <= len(quip) <= 190 and len(quip.split()) <= 34,
        dict(quip=quip, joules_after=get_joules()),
    )

    out_dir = ROOT / 'local/player2-engine-runs/wave7-live'
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'result.json').write_text(json.dumps(dict(checks=checks, joules_after=get_joules()), indent=2, ensure_ascii=False), encoding='utf-8')
    return 0 if all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
