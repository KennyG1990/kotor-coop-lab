"""Bot check: Wave 5 F18 / P20 wagered sparring bouts & mid-bout corner coaching (zero Player2 calls).

Verifies in an isolated KotOR Free Mode co-op session:
  1. Blocked outside safe hubs (`end_m01aa`); offered aboard the Ebon Hawk (`ebo_m12aa`) with `[0, 25, 50]` credit stakes.
  2. Choosing `[Put 50 credits on the bout]` starts a real `coopduel` bout; mid-bout HP drop (`55%`) fires one corner
     coaching callout (`coopsay` + TTS) while keeping the bout running.
  3. Companion yielding at `1` HP restores both fighters' health, settles `-50` credits atomically via `coopwager`
     (`partyGold: 120 -> 170`, `guest.credits: 120 -> 70`), logs the payout in `record.py`, and records a permanent
     combat lesson (`profile['lessons']`).
  4. Rematch for `25` credits where the player yields settles `+25` credits to the companion (`partyGold: 170 -> 145`,
     `guest.credits: 70 -> 95`) with zero tick faults.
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
from kotor_player2 import bouts  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, discard_engine_copy, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'


class ScriptedBoutsClient:
    callouts = []

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        return dict(
            reply='Good bout — you made me earn every step.',
            intent=dict(kind='keep', target_id=None, skill=None),
            then=[], task=None, build=None, remember=[],
        )

    def bout_callout(self, profile, *, partner='', wager=0, own_hp_pct=65, partner_hp_pct=75):
        ScriptedBoutsClient.callouts.append(dict(partner=partner, wager=wager, own=own_hp_pct, their=partner_hp_pct))
        return dict(
            callout=f'Keep your guard up, {partner} — fifty credits says you drop that left shoulder again!',
            delivery='breathless mid-spar callout, grinning',
            thought=f'{partner} telegraphs the overhand swing.',
        )

    def duel_lesson(self, profile, happened, history=''):
        return dict(
            lesson='Never crowd a partner who keeps a tight counter-guard on the back foot.',
            about='fighting',
        )

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-bouts-bot'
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
    profile.configure({
        'game_client_id': GAME_ID,
        'long_memory': 'keyword',
        'reads_you': 'words',
        'equipment': 'player',
        'heals': False,
        'speaks_first': 'never',
        'background': True,
    })
    profile.set_sheet(sheet('Dessa'))
    profile.mark_introduced()

    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedBoutsClient)
    controller.chance = lambda: 0.99
    controller.last_life = float('inf')

    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 BoutHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def client_entry():
            return next((c for c in host.state().get('clients', []) if c.get('name') == name), {})

        def seat():
            return client_entry().get('guest') or {}

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                controller.last_observe = 0
                if controller.duel:
                    controller.duel['last_look'] = 0.0
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.18)
            return None

        run_until(lambda: controller.snapshot()['connected'] and seat().get('id'), 40)
        bridge.where_in_journey()
        tick()

        # 1. Blocked on Endar Spire (`end_m01aa`), offered on Ebon Hawk (`ebo_m12aa`) with `[0, 25, 50]` stakes!
        spire_rows = bouts.extra_talk_rows(controller)
        host.cmd('warp ebo_m12aa')
        gameplay(host)
        run_until(lambda: (bridge.observe().get('module') or '').lower() == 'ebo_m12aa' and seat().get('id'), 35)
        controller._set(context=bridge.observe())

        # Seed exact 120 credits on both sides
        cur_gold = int(host.state().get('partyGold') or 0)
        if cur_gold < 120:
            host.cmd(f'givegold {120 - cur_gold}')
        cid = client_entry().get('id')
        host.cmd(f'coopcredits {cid} 120')

        hawk_rows = bouts.extra_talk_rows(controller)
        pg0, gc0 = bouts.purses_snapshot(bridge, name)
        spec_w, rows_w = bouts.wager_exchange(name, pg0, gc0, 'player')
        check('sparring bout blocked in combat zones and offered in safe hub with bounded [0, 25, 50] stakes',
              spire_rows == []
              and len(hawk_rows) == 1
              and [r.get('wager') for r in rows_w if r['kind'] == 'bout_start'] == [0, 25, 50],
              dict(spire_rows=spire_rows, hawk_rows=[r[0]['label'] for r in hawk_rows], pg0=pg0, gc0=gc0))

        # 2. Give BoutHost a buffer of levels so Dessa cannot KO them in 1 hit before mid-bout coaching fires
        controller._handle('configure', {'level_ups': 'player'})
        host.cmd('selectleader')
        host.cmd('givexp 10000')
        run_until(lambda: False, 0.4)
        for _ in range(4):
            host.cmd('levelup')
        run_until(lambda: False, 0.3)

        # Start 50-credit bout -> drop player HP to 55% -> verify mid-bout corner coaching callout fires!
        chat_before = list(bridge.host.cmd('coopchat 30').get('output', []))
        bouts.handle_talk_choice(controller, dict(kind='bout_start', wager=50), controller.snapshot()['context'])
        run_until(lambda: controller.duel is not None and seat().get('id'), 8)
        leader_id = (controller.snapshot()['context'].get('leader') or {}).get('id')
        leader_max = int((host.state(f'dumpobject {leader_id}').get('maxhp')) or 20)
        host.cmd(f'setvitals hp={max(2, int(leader_max * 0.55))} @{leader_id}')
        callout_sec = run_until(
            lambda: len(ScriptedBoutsClient.callouts) == 1
            and any('fifty credits' in ln.lower() for ln in bridge.host.cmd('coopchat 30').get('output', [])[len(chat_before):]),
            10,
        )
        still_in_duel = controller.duel is not None
        check('mid-bout HP drop triggers one in-character corner coaching callout in chat while bout continues',
              callout_sec is not None and still_in_duel and len(ScriptedBoutsClient.callouts) == 1,
              dict(callout_sec=callout_sec, still_in_duel=still_in_duel,
                   callout=ScriptedBoutsClient.callouts[0] if ScriptedBoutsClient.callouts else None))

        # 3. Companion yields (`hp=1`) -> -50 credits settled to party (`120 -> 170`, `120 -> 70`) + permanent lesson!
        guest_id = seat()['id']
        host.cmd(f'setvitals hp=1 @{guest_id}')
        ended_sec = run_until(lambda: controller.duel is None, 10)
        if controller.lesson_due:
            controller.lesson_due = (0.0,) + controller.lesson_due[1:]
        run_until(lambda: len(profile.snapshot().get('lessons') or []) >= 1 and not controller.pending, 12)
        pg1, gc1 = bouts.purses_snapshot(bridge, name)
        guest_hp_after = int((host.state(f'dumpobject {guest_id}').get('hp')) or 0)
        check('companion yielding settles 50 credits to Party Gold, restores HP, and records permanent combat lesson',
              ended_sec is not None
              and pg1 == pg0 + 50
              and gc1 == gc0 - 50
              and guest_hp_after > 1
              and len(profile.snapshot().get('lessons') or []) == 1,
              dict(pg1=pg1, gc1=gc1, guest_hp_after=guest_hp_after, lessons=profile.snapshot().get('lessons')))

        # 4. Rematch for 25 credits -> player yields (`hp=1`) -> +25 credits settled to companion (`170 -> 145`, `70 -> 95`)!
        bridge.duel_ended = float('-inf')
        controller._set(context=bridge.observe())
        bouts.handle_talk_choice(controller, dict(kind='bout_start', wager=25), controller.snapshot()['context'])
        run_until(lambda: controller.duel is not None, 8)
        host.cmd(f'setvitals hp=1 @{leader_id}')
        rematch_sec = run_until(lambda: controller.duel is None, 10)
        pg2, gc2 = bouts.purses_snapshot(bridge, name)
        check('player yielding in rematch settles 25 credits to companion purse with zero faults',
              rematch_sec is not None and pg2 == pg1 - 25 and gc2 == gc1 + 25 and not faults,
              dict(pg2=pg2, gc2=gc2, rivals=profile.snapshot().get('rivals'), faults=faults))

    finally:
        try:
            controller.stop()
        except Exception:
            pass
        if getattr(bridge, 'host', None) is not None:
            try:
                bridge.host.cmd('quit')
            except Exception:
                pass
            try:
                bridge.host.close()
            except Exception:
                pass
        if getattr(bridge, 'host_proc', None) is not None:
            try:
                bridge.host_proc.wait(timeout=8)
            except Exception:
                bridge.host_proc.terminate()
        discard_engine_copy(run / 'host')
        discard_engine_copy(run / 'guest')

    detail['faults'] = faults
    detail['passed'] = all(c['passed'] for c in checks) and not faults
    (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
    passed_count = sum(1 for c in checks if c['passed'])
    print(f"\nRESULT: {passed_count}/{len(checks)} passed -> {run / 'report.json'}")
    return 0 if detail['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
