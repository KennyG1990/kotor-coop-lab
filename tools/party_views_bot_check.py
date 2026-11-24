"""Bot check: Witness + party_views.py end-to-end in a hidden KotOR co-op game (zero Player2 calls).

Starts a hidden host + guest, spawns canonical party member Carth into the host's party ('spawncompanion p_carth 1'),
runs Carth's real engine conversation branches so Witness records >= 4 real dialogue lines while observe() reports
Carth in context['party_with_you'], verifies Controller._maybe_party_view forms and stores an 'opinion' ('concluded')
entry automatically, and verifies Stage-3 Controller._known surfaces that earned impression.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import party_views  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'


class ScriptedPartyViewClient:
    formed = []

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        return dict(reply='Ready.', intent=dict(kind='keep', target_id=None, skill=None),
                    then=[], task=None, build=None, remember=[])

    def form_party_view(self, profile, member_name, evidence, previous=''):
        ScriptedPartyViewClient.formed.append(dict(member=member_name, evidence=list(evidence)))
        return f'Steady hand with a blaster, though {member_name} keeps every thought behind a wall.'

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-party-views-bot'
    run.mkdir(parents=True)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults = [], []
    chosen = engine_set(ROOT)
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'], checks=checks)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:480]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words',
                       'equipment': 'player', 'heals': False, 'speaks_first': 'never'})
    profile.set_sheet(sheet('Dessa'))
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedPartyViewClient)
    controller.chance = lambda: 0.99
    controller.last_life = float('inf')

    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 PartyHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def seat():
            return next((c.get('guest') or {} for c in host.state().get('clients', []) if c.get('name') == name), {})

        def run_until(done, seconds, advance=True):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                if advance:
                    advance_dialogue(host)
                controller.last_observe = 0
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.18)
            return None

        run_until(lambda: controller.snapshot()['connected'] and seat().get('id'), 40)
        for _ in range(3):
            controller.last_observe = 0
            tick()
            time.sleep(0.2)

        # Spawn canonical party member Carth into slot 1 of the host's party!
        spawn_reply = host.cmd('spawncompanion p_carth 1')
        run_until(
            lambda: any('Carth' in p for p in ((controller.snapshot().get('context') or {}).get('party_with_you') or [])),
            10, advance=False)

        pts = list((controller.snapshot().get('context') or {}).get('party_with_you') or [])
        member = next((p for p in pts if 'Carth' in p), None)
        check('host engine reports canonical companion in party_with_you', bool(member),
              dict(member=member, party_with_you=pts, spawn=spawn_reply.get('output')))

        target_name = member or 'Carth'
        rec = controller._memory()

        def member_conv_lines():
            return [e for e in rec.about(target_name, limit=30) if e['kind'] == 'conversation']

        host.cmd('autoskipenable 0')
        st_party = host.state('dumpstate 60')
        member_obj = next((p for p in st_party.get('party', []) if p.get('name') == target_name), None)
        member_id = (member_obj or {}).get('id')
        for branch in (0, 1, 2):
            if len(member_conv_lines()) >= party_views.MIN_LINES:
                break
            if member_id:
                host.cmd(f'click {member_id} now')
                time.sleep(0.6)
            if not host.state('dumpstate').get('conversation'):
                host.cmd('startconversation k_hcar_dialog')
                time.sleep(0.4)
            if not host.state('dumpstate').get('conversation'):
                host.cmd('startconversation tar02_carth021')
            began_t = time.monotonic()
            picked_branch = False
            while time.monotonic() - began_t < 12:
                sd = host.state('dumpstate')
                conv = sd.get('conversation')
                if conv:
                    if conv.get('entryEnded') and conv.get('replies'):
                        idx = min(branch if not picked_branch else 0, len(conv['replies']) - 1)
                        host.cmd(f'pickreply {idx}')
                        picked_branch = True
                    else:
                        host.cmd('skipentry')
                elif picked_branch:
                    break
                controller.last_observe = 0
                tick()
                time.sleep(0.2)
            for _ in range(3):
                controller.last_observe = 0
                tick()
                time.sleep(0.2)

        lines_now = member_conv_lines()
        check('witness recorded >= 4 real engine dialogue lines involving party member',
              len(lines_now) >= party_views.MIN_LINES,
              dict(member=target_name, count=len(lines_now), sample=[e['text'] for e in lines_now[:3]]))

        controller.party_view_after = 0.0
        formed_sec = run_until(
            lambda: any(e['kind'] == 'opinion' for e in rec.about(target_name, limit=10)),
            15, advance=False)
        opinions = [e for e in rec.about(target_name, limit=10) if e['kind'] == 'opinion']
        check('controller formed and stored party_view opinion entry',
              formed_sec is not None and len(opinions) == 1 and opinions[0]['how'] == 'concluded'
              and opinions[0]['source'].get('party_view') == target_name,
              opinions[0] if opinions else None)

        known = dict(controller._known(rec, controller.snapshot().get('context') or {}, named=[], now=int(rec.last_played or 0)))
        check('stage-3 who-you-know surfaces earned opinion without needing member named',
              target_name in known and any('you concluded this' in line for line in known[target_name]),
              known.get(target_name))
        check('no controller tick faults occurred', not faults, faults[:3])
    finally:
        controller.close_memory()
        bridge.close()

    detail['faults'] = faults
    (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'party_views_bot_check: {passed}/{len(checks)} passed -> {run / "report.json"}', flush=True)
    os._exit(0 if passed == len(checks) else 1)


if __name__ == '__main__':
    main()
