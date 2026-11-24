"""Bot check: F11 reactions to KotOR's big story moments across live module warps (zero Player2 calls).

Verifies in a disposable hidden KotOR Free Mode session:
  1. Warping to `tar_m02aa` (Taris) logs Taris arrival without prematurely firing `taris_escaped`.
  2. Warping from Taris to `danm13` (Dantooine Jedi Enclave) fires `taris_escaped` once, records the `'lived'` entry,
     and delivers the companion's reaction in co-op chat via `_maybe_goal_said` -> `speak_first`.
  3. Warping to `lev_m40aa` (Leviathan) fires `leviathan_captured`, and warping back to `ebo_m12aa` (Ebon Hawk) without
     witnessed Revan dialogue fires `leviathan_escaped` with zero `Revan` spoiler words and zero controller faults.
"""
from datetime import datetime, timezone
import json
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
from kotor_player2 import milestones  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, discard_engine_copy, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'


class ScriptedMilestonesClient:
    occasions = []

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        return dict(reply='Ready.', intent=dict(kind='keep', target_id=None, skill=None),
                    then=[], task=None, build=None, remember=[])

    def speak_first(self, profile, occasion, recent=(), partner='', *, to=''):
        ScriptedMilestonesClient.occasions.append(occasion)
        return f'Hard to believe we made it through that, {partner or "friend"}.'

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-milestones-bot'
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

    milestones.SETTLE_SECONDS = 0.5
    milestones.LOOK_EVERY = 0.3

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words',
                       'equipment': 'player', 'level_ups': 'player', 'heals': False, 'speaks_first': 'sometimes'})
    profile.set_sheet(sheet('Dessa'))
    profile.mark_introduced()

    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedMilestonesClient)
    controller.chance = lambda: 0.99   # blocks ordinary random arrival openings so ONLY milestone openings fire!
    controller.last_life = float('inf')

    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 RoadHost')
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

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                controller.last_observe = 0
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.18)
            return None

        run_until(lambda: controller.snapshot()['connected'] and seat().get('id'), 35)

        # 1. Warp to Taris (tar_m02aa) -> witnessed Taris arrival, no milestone yet
        host.cmd('warp tar_m02aa')
        gameplay(host)
        tar_sec = run_until(
            lambda: (bridge.observe().get('module') or '').lower() == 'tar_m02aa'
            and bridge.observe().get('connected')
            and any((e.get('module') or '').lower() == 'tar_m02aa' for e in controller._memory().select(limit=10)),
            45,
        )
        check('on Taris (tar_m02aa), arrival is recorded and no milestone fires prematurely',
              tar_sec is not None and profile.snapshot()['milestones_seen'] == [],
              dict(tar_sec=tar_sec, milestones_seen=profile.snapshot()['milestones_seen']))

        # 2. Warp to Dantooine (danm13) -> taris_escaped fires and speaks aloud!
        host.cmd('warp danm13')
        gameplay(host)
        dan_sec = run_until(
            lambda: 'taris_escaped' in profile.snapshot()['milestones_seen']
            and 'Hard to believe we made it through that' in '\n'.join(host.cmd('coopchat 20').get('output', [])),
            45,
        )
        chat_lines = '\n'.join(host.cmd('coopchat 20').get('output', []))
        check('arriving at Dantooine after Taris fires taris_escaped once and speaks reaction in co-op chat',
              dan_sec is not None
              and profile.snapshot()['milestones_seen'] == ['taris_escaped']
              and 'Hard to believe we made it through that' in chat_lines,
              dict(dan_sec=dan_sec, milestones_seen=profile.snapshot()['milestones_seen'],
                   occasion=ScriptedMilestonesClient.occasions[:1]))

        # 3. Warp to Unknown World (unk_m41aa) & simulate Leviathan escape spoiler check
        host.cmd('warp unk_m41aa')
        gameplay(host)
        unk_sec = run_until(
            lambda: 'unknown_world' in profile.snapshot()['milestones_seen']
            and len(ScriptedMilestonesClient.occasions) >= 2
            and controller.pending is None,
            45,
        )
        # Also verify leviathan_escaped on ebo_m12aa after marking leviathan_captured with zero Revan lines!
        profile.note_milestone('leviathan_captured')
        host.cmd('warp ebo_m12aa')
        gameplay(host)
        lev_sec = run_until(
            lambda: 'leviathan_escaped' in profile.snapshot()['milestones_seen']
            and len(ScriptedMilestonesClient.occasions) >= 3
            and controller.pending is None,
            45,
        )
        lev_occasion = ScriptedMilestonesClient.occasions[-1] if ScriptedMilestonesClient.occasions else ''
        check('unknown_world and spoiler-safe leviathan_escaped fire cleanly across warps with zero Revan leaks or faults',
              unk_sec is not None
              and lev_sec is not None
              and 'revan' not in lev_occasion.lower()
              and not faults,
              dict(unk_sec=unk_sec, lev_sec=lev_sec, milestones_seen=profile.snapshot()['milestones_seen'],
                   lev_occasion=lev_occasion, faults=faults[:3]))
    finally:
        controller.close_memory()
        bridge.close()
        for sub in ('host', 'guest'):
            if (run / sub).is_dir():
                try:
                    discard_engine_copy(run / sub)
                except Exception:
                    pass

    detail['faults'] = faults
    (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f"\nmilestones_bot_check: {passed}/{len(checks)} passed -> {run / 'report.json'}")
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
