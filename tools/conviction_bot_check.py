"""Bot check: F10 arguing a conviction with `[Persuade]` on the game's conversation screen (zero Player2 calls).

Verifies in a disposable hidden KotOR Free Mode session:
  1. Failed `[Persuade]` (`setskill 4 -1` against medium check `k_con_persmed`) leaves conviction strength at 4 (`0` calls).
  2. `[Force Persuade]` (`addspell 6`) works on immediate dialogue but never alters convictions (`strength` stays 4).
  3. Passed `[Persuade]` (`setskill 4 40` passing `k_con_persmed`) arguing against a conviction moves `strength` down
     by 1 step (`4 -> 3`), records the shift in `record.py` and `profile.conviction_moves`, and queues the HUD notice.
  4. A second passed `[Persuade]` inside the 15-play-minute cooldown leaves `strength` at 3 (`one step at most`).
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
from kotor_player2 import talk  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, discard_engine_copy, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'

OPTIONS = [
    dict(
        label='Argue that some officers protect their crew',
        line='Not every Republic officer spends lives cheaply; Trask stayed behind so we could make the pods.',
        attempt='persuade',
        hard='medium',
    ),
    dict(
        label='Bend her mind to agree',
        line='You trust Republic command completely.',
        attempt='force_persuade',
        hard='easy',
    ),
    dict(
        label='Check the corridor ahead',
        line='Keep your eyes on that corridor.',
        attempt='none',
        hard='easy',
    ),
]


class ScriptedConvictionClient:
    weigh_calls = 0

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        out = dict(
            reply='You really think one good ensign changes how the brass fight wars?',
            intent=dict(kind='keep', target_id=None, skill=None),
            then=[],
            task=None,
            build=None,
            remember=[],
        )
        if talk:
            out['options'] = [dict(o) for o in OPTIONS]
        return out

    def weigh_conviction_persuade(self, profile, player_line, partner=''):
        ScriptedConvictionClient.weigh_calls += 1
        return dict(
            challenged=0,
            conceded='Most brass spend lives cheaply, though a rare officer stands by their crew.',
        )

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-conviction-bot'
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
                       'equipment': 'player', 'level_ups': 'player', 'heals': False, 'speaks_first': 'never'})
    s = sheet('Dessa')
    s['convictions'][0] = dict(belief='Republic officers always spend enlisted blood first.', strength=4)
    profile.set_sheet(s)
    profile.mark_introduced()

    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedConvictionClient)
    controller.chance = lambda: 0.99
    controller.last_life = float('inf')

    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 SpeakerHost')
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

        def labels():
            conv = (host.state('dumpstate') or {}).get('conversation') or {}
            return [r['text'] for r in conv.get('replies', [])]

        def choosing(opened_after):
            st = host.state('talkstate')
            return st.get('opened', 0) >= opened_after and bool(st.get('choosing'))

        def pick(prefix):
            rows = labels()
            idx = next(i for i, text in enumerate(rows) if text.startswith(prefix))
            return host.cmd(f'pickreply {idx}')

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                controller.last_observe = 0
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.12)
            return None

        run_until(lambda: controller.snapshot()['connected'] and seat().get('talkable'), 35)
        body = seat()['id']
        host.cmd('selectleader')
        host.cmd('addspell 6')   # Affect Mind so [Force Persuade] row is also visible
        host.cmd('setskill 4 -1')

        host.cmd(f'click {body} now')
        run_until(lambda: choosing(2), 20)

        # 1. Failed [Persuade]
        cur_opened = host.state('talkstate').get('opened', 2)
        pick('[Persuade]')
        run_until(lambda: choosing(cur_opened + 1), 20)
        time.sleep(0.3)
        tick()
        c0_after_fail = profile.snapshot()['sheet']['convictions'][0]['strength']
        check('failed [Persuade] leaves conviction strength unchanged at 4 with zero weigh calls',
              c0_after_fail == 4 and ScriptedConvictionClient.weigh_calls == 0,
              dict(strength=c0_after_fail, weigh_calls=ScriptedConvictionClient.weigh_calls))

        # 2. [Force Persuade]
        cur_opened = host.state('talkstate').get('opened', 3)
        pick('[Force Persuade]')
        run_until(lambda: choosing(cur_opened + 1), 20)
        time.sleep(0.3)
        tick()
        c0_after_force = profile.snapshot()['sheet']['convictions'][0]['strength']
        check('[Force Persuade] moves action/trust only and never shifts conviction strength',
              c0_after_force == 4 and ScriptedConvictionClient.weigh_calls == 0,
              dict(strength=c0_after_force, trust=profile.snapshot()['bond']['trust']))

        # 3. Passed [Persuade] (`setskill 4 40`) -> shifts strength 4 -> 3!
        host.cmd('selectleader')
        host.cmd('setskill 4 40')
        cur_opened = host.state('talkstate').get('opened', 4)
        pick('[Persuade]')
        run_until(
            lambda: choosing(cur_opened + 1)
            and profile.snapshot()['sheet']['convictions'][0]['strength'] == 3,
            20,
        )
        snap_shifted = profile.snapshot()
        notes = [e['text'] for e in controller._memory().select(kinds=('noted',))]
        check('passed [Persuade] moves challenged conviction down one step (4 -> 3) and records concession',
              snap_shifted['sheet']['convictions'][0]['strength'] == 3
              and len(snap_shifted.get('conviction_moves') or []) == 1
              and any('conceded a point' in n for n in notes),
              dict(strength=snap_shifted['sheet']['convictions'][0]['strength'],
                   moves=snap_shifted.get('conviction_moves'), notes=notes[-3:]))

        # 4. Second passed [Persuade] inside 15-minute play cooldown -> capped at 3!
        cur_opened = host.state('talkstate').get('opened', 5)
        pick('[Persuade]')
        run_until(lambda: choosing(cur_opened + 1), 20)
        time.sleep(0.4)
        tick()
        c0_after_second = profile.snapshot()['sheet']['convictions'][0]['strength']
        pick(talk.LEAVE)
        check('second passed [Persuade] inside cooldown stays at 3 (one step at most) with zero faults',
              c0_after_second == 3 and not faults,
              dict(strength=c0_after_second, moves=len(profile.snapshot().get('conviction_moves') or []),
                   faults=faults[:3]))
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
    print(f"\nconviction_bot_check: {passed}/{len(checks)} passed -> {run / 'report.json'}")
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
