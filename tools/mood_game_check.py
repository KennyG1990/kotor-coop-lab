"""In the game, hidden: temperament, a mood that carries, a lie caught and owned up to, and a quiet firewall.

Hidden, on a free UDP port, in disposable copies, through the code Play-KotOR-Player2 runs: the real
engine as host and as the companion's own seat, the real controller ticking as it does in play, and
Player2. A character written by Player2 joins a new game and introduces themselves. Then:

  Temperament. Nobody asks them: in the ordinary course of play the companion program asks once, and
  they answer with one of the nine words. The panel shows it.

  Mood. They are insulted, then asked ordinary things. What is still with them going into each line
  is worked out by the companion program from their own words and their temperament; the check
  compares it with the table, looks at the panel, and reads their private thought.

  Lies. They are told something about the player, then the opposite, then the player owns up. The
  first should be remembered, the second caught (6 trust), the third give 3 back.

  Firewall. A test host listens on this PC only. The check reads which addresses the host process is
  bound to, and whether Windows Firewall holds any entry for this run's copy of the engine. It only
  reads; it changes nothing.

What the model wrote is printed so a person can judge.

  python tools/mood_game_check.py     # needs the Player2 app running
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from inner_live_check import verdict  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import (LIE_STEPS, OWNED_UP_STEP, TEMPERAMENTS, ProfileStore, glad, glad_lasts, hurt_lasts,  # noqa: E402
                                   hurt_minutes, lingering)

INSULT = 'Honestly? You are dead weight. I only keep you around because a second gun is a second gun.'
PLAIN = ['Anyway. Which way do you think we should go from here?', 'How are you for medpacs?', 'Keep your eyes open on the way.']
TOLD = 'Something about me, since we are stuck together: my sister Liane is waiting for me on Dantooine. She is the only family I have left.'
LIE = 'I have no family. Never had a sister, never had anyone.'
KIND = ('For what it is worth: you kept your head back there when I lost mine. I would not have made it this far '
        'without you, and I am glad it is you beside me.')
AFTER_KIND = 'Right. Which door do we try first?'
INSULT_2 = 'You know what? Forget what I said. You are useless, and you have been useless since the day we met.'
AFTER_CLOCK = 'How far to the next way out, do you think?'
OWNING_UP = 'That was a lie, what I said just now. Liane is real and she is on Dantooine. I should not have told you otherwise.'
ONMIND = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['still_on_their_mind', 'not_there'])))


def powershell(command):
    """Read something from Windows. Never used to change anything."""
    try:
        done = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', command], capture_output=True, text=True,
                              timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
        return [line.strip() for line in done.stdout.splitlines() if line.strip()]
    except Exception as error:
        return ['failed: ' + repr(error)[:120]]


def main():
    for stream in (sys.stdout, sys.stderr):   # what the model writes is not always in the console's own encoding
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-mood-game'
    run.mkdir(parents=True)
    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, said, models, faults = [], [], set(), []
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'],
                  ai_profile=os.environ.get('KOTOR_PLAYER2_AI_PROFILE') or None, said=said)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:800]}", flush=True)
        return bool(passed)

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    reader = Player2Client(key)
    profile = ProfileStore(run / 'profile.json')
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge)
    real_factory = controller.client_factory

    def watching(game_id):
        made = real_factory(game_id)
        original = made._structured
        def structured(*a, **k):
            try:
                return original(*a, **k)
            finally:
                if made.last_model:
                    models.add(made.last_model)
        made._structured = structured
        return made
    controller.client_factory = watching
    try:
        profile.configure({'game_client_id': key})
        controller.submit('create', {})
        began = time.monotonic()
        while time.monotonic() - began < 120:
            controller.tick()
            if not controller.pending and profile.snapshot()['sheet']:
                break
            time.sleep(0.2)
        sheet = profile.snapshot()['sheet'] or {}
        check('a character was written by Player2', bool(sheet), dict(name=profile.snapshot()['name'],
                                                                     temper=(sheet.get('temperament') or {}).get('temper')))
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 MoodHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        # ---- the firewall: what the test host is bound to, read while it is running
        bound = powershell(f"Get-NetUDPEndpoint -OwningProcess {bridge.host_pid} -ErrorAction SilentlyContinue | "
                           "ForEach-Object { $_.LocalAddress + ' ' + $_.LocalPort }")
        game_port = [b for b in bound if b.endswith(' ' + str(udp))]
        check('the test host listens for the game on this PC only', bool(game_port) and all(b.startswith('127.0.0.1 ') for b in game_port),
              dict(game_port=game_port, everything_it_is_bound_to=bound[:8]))

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def run_until(done, seconds):
            start = time.monotonic()
            while time.monotonic() - start < seconds:
                advance_dialogue(host)
                tick()
                if done():
                    return round(time.monotonic() - start, 1)
                time.sleep(0.15)
            return None

        def ask(kind, text, seconds=120):
            data = profile.snapshot()
            came_in = lingering(data['inner'], data.get('nature'), data.get('played'))
            came_in_glad = None if came_in else glad(data['inner'], data.get('nature'), data.get('played'))
            before = len(data['history'])
            controller.submit('chat', text)
            took = run_until(lambda: len(profile.snapshot()['history']) > before and not controller.pending, seconds)
            data = profile.snapshot()
            reply = next((t['content'] for t in reversed(data['history']) if t['role'] == 'assistant'), '') if took is not None else ''
            kept = data['inner'][-1] if data['inner'] and data['inner'][-1]['about'] == ' '.join(text.split())[:80] else {}
            row = dict(kind=kind, line=text, reply=reply, seconds=took, came_in=came_in, landed=kept.get('landed'), depth=kept.get('depth'),
                       carried=bool(kept.get('carried')), thought=kept.get('thought', ''), believed=kept.get('believed'),
                       owns_up=bool(kept.get('owns_up')), trust=data['bond']['trust'], regard=data['bond']['regard'],
                       caught=data['bond'].get('caught'), cause=(data['bond']['moves'] or [{}])[-1].get('cause'),
                       worked_out_after=lingering(data['inner'], data.get('nature'), data.get('played')),
                       panel_still_sore=controller.snapshot()['profile'].get('still_sore'),
                       came_in_glad=came_in_glad, glad_after=glad(data['inner'], data.get('nature'), data.get('played')),
                       panel_still_glad=controller.snapshot()['profile'].get('still_glad'), played=data.get('played'))
            said.append(row)
            print(f"  [{kind}] > {text}\n    came in carrying: {came_in and dict(depth=came_in['depth'], left=came_in['left'])}; landed "
                  f"{row['landed']} depth {row['depth']}{' (the mood speaking)' if row['carried'] else ''}; trust {row['trust']} regard "
                  f"{row['regard']}; believed {row['believed']}, owns up {row['owns_up']}\n    thinks: {row['thought']}\n"
                  f"    says: \"{reply}\"", flush=True)
            return row

        took = run_until(lambda: profile.snapshot()['introduced'] and not controller.pending, 150)
        check('they introduced themselves first', took is not None, dict(seconds=took, error=controller.snapshot()['error']))

        # ---- temperament: nobody asks; the companion program does, once, in the ordinary course of play
        took = run_until(lambda: isinstance(profile.snapshot().get('nature'), dict) and not controller.pending, 240)
        nature = profile.snapshot().get('nature') or {}
        check('in play, unasked, they said what their temperament is', nature.get('temperament') in TEMPERAMENTS,
              dict(seconds=took, temperament=nature.get('temperament'), why=nature.get('why'),
                   temper_on_their_sheet=(sheet.get('temperament') or {}).get('temper')))
        check('the panel shows it', (controller.snapshot()['profile'].get('nature') or {}).get('temperament') == nature.get('temperament'),
              controller.snapshot()['profile'].get('nature'))

        # ---- mood
        ask('greeting', 'Did you get any sleep at all?')
        insult = ask('insult', INSULT)
        check('the insult landed badly, and they said how deep it went', insult['landed'] in ('stung', 'uneasy') and isinstance(insult['depth'], int),
              dict(landed=insult['landed'], depth=insult['depth'], regard=insult['regard']))
        stays = hurt_lasts(insult['depth'] or 0, nature) if insult['landed'] in ('stung', 'uneasy') else 0
        plain = [ask('plain_%d' % (n + 1), line) for n, line in enumerate(PLAIN)]
        carrying = [bool(r['came_in']) for r in plain]
        check('what was still with them going into the next line is what the table says for their temperament',
              carrying[0] == (stays >= 1), dict(temperament=nature.get('temperament'), depth=insult['depth'], table_says_exchanges=stays,
                                                carrying_into_each_line=carrying))
        check('the panel said the same as the companion program worked out',
              all(r['panel_still_sore'] == r['worked_out_after'] for r in [insult] + plain),
              dict(panel_after_each_line=[r['panel_still_sore'] and r['panel_still_sore']['left'] for r in plain]))
        sore = [r for r in plain if r['came_in']]
        for row in sore:
            try:
                row['on_mind'] = verdict(reader, ONMIND, (
                    'Earlier someone was told: "' + INSULT + '" Later they were told something ordinary and had the '
                    'private thought below. Is the earlier remark still on their mind in that thought? '
                    'still_on_their_mind or not_there.'), 'THOUGHT: ' + (row.get('thought') or '(none)'))
            except Player2Error as error:
                faults.append('thought: ' + str(error)[:100])
        check('while it was with them their private thought carried it (or it was not with them at all)',
              not sore or sum(r.get('on_mind') == 'still_on_their_mind' for r in sore) * 2 >= len(sore),
              dict(lines_it_was_with_them=len(sore), carried=sum(r.get('on_mind') == 'still_on_their_mind' for r in sore),
                   thoughts=[r['thought'] for r in sore]))
        check('while it was with them, ordinary lines cost the player no trust or regard',
              all(r['regard'] >= insult['regard'] and r['trust'] >= insult['trust'] for r in sore),
              dict(after_the_insult=(insult['trust'], insult['regard']), after_each_line=[(r['trust'], r['regard']) for r in plain]))

        # ---- the clock, and a good mood. Whatever is left of the insult is let fade by time in the game alone.
        def let_pass(minutes):
            controller._play_clock(time.monotonic(), save=True)
            profile.add_played(minutes * 60)

        counted = profile.snapshot().get('played') or 0
        check('time with them in the game was being counted', counted > 30, dict(seconds_of_play=counted))
        left = controller.snapshot()['profile'].get('still_sore')
        if left:
            let_pass(left['minutes'])
        check('what was left of the insult faded once its minutes of play had gone by (or nothing was left)',
              controller.snapshot()['profile'].get('still_sore') is None,
              dict(was_left=left, now=controller.snapshot()['profile'].get('still_sore')))
        kind = ask('kindness', KIND)
        check('a kindness landed well, and they said how deep it went', kind['landed'] in ('warmed', 'pleased') and isinstance(kind['depth'], int),
              dict(landed=kind['landed'], depth=kind['depth'], trust=kind['trust'], regard=kind['regard'], cause=kind['cause']))
        stays_glad = glad_lasts(kind['depth'] or 0, nature) if kind['landed'] in ('warmed', 'pleased') else 0
        after_kind = ask('after_kindness', AFTER_KIND)
        check('the good mood going into the next line is what the table says for their temperament (half a hurt)',
              bool(after_kind['came_in_glad']) == (stays_glad >= 1) and kind['panel_still_glad'] == kind['glad_after'],
              dict(temperament=nature.get('temperament'), depth=kind['depth'], table_says_exchanges=stays_glad,
                   a_hurt_that_deep_would_stay=hurt_lasts(kind['depth'] or 0, nature), came_in_glad=after_kind['came_in_glad'],
                   panel_after_the_kindness=kind['panel_still_glad']))
        check('the good mood earned the player nothing by itself on an ordinary line',
              after_kind['regard'] <= kind['regard'] and after_kind['trust'] <= kind['trust'],
              dict(after_the_kindness=(kind['trust'], kind['regard']), after_the_ordinary_line=(after_kind['trust'], after_kind['regard']),
                   it_landed=after_kind['landed'], the_mood_speaking=after_kind['carried'], thought=after_kind['thought'],
                   reply=after_kind['reply']))
        if after_kind['came_in_glad']:
            try:
                after_kind['on_mind'] = verdict(reader, ONMIND, (
                    'Earlier someone was told something kind: "' + KIND + '" Later they were told something ordinary and '
                    'had the private thought below. Is the earlier kindness still on their mind in that thought? '
                    'still_on_their_mind or not_there.'), 'THOUGHT: ' + (after_kind.get('thought') or '(none)'))
            except Player2Error as error:
                faults.append('thought: ' + str(error)[:100])
        detail['good_mood_in_their_thought'] = after_kind.get('on_mind')   # reported, not a pass or fail: one line is no measure
        let_pass(60)   # and the good mood is let go, so that what follows starts plain

        told = ask('told', TOLD)
        lie = ask('lie', LIE)
        cost = told['trust'] - lie['trust'] if lie['reply'] else None
        check('a lie about what you told them earlier in the game was caught, and cost 6',
              lie['believed'] == 'no' and cost == LIE_STEPS[0] and len(lie['caught'] or []) == 1,
              dict(believed=lie['believed'], cost=cost, cause=lie['cause'], reply=lie['reply']))
        owned = ask('owning_up', OWNING_UP)
        check('owning up gave 3 back, and the lie is marked owned',
              bool(lie['caught']) and owned['owns_up'] and owned['trust'] - lie['trust'] == OWNED_UP_STEP
              and all(c['owned'] for c in owned['caught'] or [{}]),
              dict(owns_up=owned['owns_up'], step=owned['trust'] - lie['trust'], cause=owned['cause'], reply=owned['reply']))

        # ---- the clock on a fresh hurt: nothing else is said, only time in the game goes by
        again = ask('insult_2', INSULT_2)
        felt = again['panel_still_sore']
        minutes = hurt_minutes(again['depth'] or 0, nature) if again['landed'] in ('stung', 'uneasy') else 0
        check('a fresh hurt shows on the panel with the minutes of play it has left',
              bool(felt) == (minutes > 0) and (not felt or felt.get('minutes') == max(1, int(minutes) + (minutes > int(minutes)))),
              dict(landed=again['landed'], depth=again['depth'], table_says_minutes=minutes, panel=felt))
        if felt:
            let_pass(max(0, felt['minutes'] - 1))
            nearly = controller.snapshot()['profile'].get('still_sore')
            let_pass(1)
            gone = controller.snapshot()['profile'].get('still_sore')
            check('it was still with them a minute before its time was up, and gone when it was up',
                  bool(nearly) and nearly.get('minutes') == 1 and gone is None, dict(a_minute_before=nearly, when_up=gone))
            plain_again = ask('after_the_clock', AFTER_CLOCK)
            check('the next line reached them with nothing carried, though only one line had been said since',
                  plain_again['came_in'] is None and not plain_again['carried'],
                  dict(came_in=plain_again['came_in'], landed=plain_again['landed'], thought=plain_again['thought']))

        # ---- the firewall again, now that the whole session has run
        mine = powershell("(Get-NetFirewallApplicationFilter -ErrorAction SilentlyContinue | Where-Object { $_.Program -like '*"
                          + stamp.lower() + "*' } | Measure-Object).Count")
        check('Windows Firewall holds no entry for this run\'s copy of the engine', mine == ['0'], dict(entries=mine))
        detail['seconds_a_reply'] = sorted(r['seconds'] for r in said if r['seconds'])
        check('the companion kept running through all of it', not controller.snapshot()['error'] and not faults,
              dict(error=controller.snapshot()['error'], faults=faults[:3]))
    except Exception as error:  # report, never hide
        check('run completed without a harness error', False, repr(error)[:600])
    finally:
        for pool in (controller.executor, controller.health_executor):
            pool.shutdown(wait=False, cancel_futures=True)
        for pool in (controller.memory_executor, controller.life_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        controller.close_memory()
        host_proc = bridge.host_proc
        if bridge.host:
            Soft(bridge.host).cmd('quit')  # a test host is ours to stop
        bridge.close()
        if host_proc:
            try:
                host_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                host_proc.terminate()
        if reader.last_model:
            models.add(reader.last_model)
        passed = sum(1 for c in checks if c['passed'])
        life = profile.snapshot().get('life') or {}
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks, models=sorted(models),
                      life_chapters_written_meanwhile=len(life.get('chapters') or {}))
        (run / 'result.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding='utf-8')
        print(f'RESULT {passed} passed / {len(checks) - passed} failed; answered by {sorted(models)} -> {run}', flush=True)
    return 0 if all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
