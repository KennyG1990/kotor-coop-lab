"""Bot check: Wave 5 F16 / P18 live whispered companion reactions during canon NPC dialogues (zero Player2 calls).

Starts a hidden KotOR Free Mode co-op session, spawns canonical NPC Carth (`p_carth`) and opens a real engine `.dlg`
conversation (`k_hcar_dialog`) with `autoskipenable 0`, and verifies:
  1. `interject.tick_interject` spots Carth's substantive canon dialogue line (`dialog != 'p2talk'`) without closing
     or hijacking the host's active NPC conversation screen (`screen == 'conversation'`).
  2. Dessa whispers her aside via `coopsay` (delivered in host co-op chat) and triggers `voice.speak_line` with her
     whispered delivery note.
  3. The whispered aside is persisted in `record.py` (`kind='said_self'`, `source.interject == True`) so she remembers
     what she whispered when talked to afterward.
  4. Same `(dialog, entry)` deduplication + `75s` cooldown prevent spam across subsequent ticks, with zero tick faults.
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
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, discard_engine_copy, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'


class ScriptedInterjectClient:
    calls = []

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        return dict(reply='Ready.', intent=dict(kind='keep', target_id=None, skill=None),
                    then=[], task=None, build=None, remember=[])

    def interject_line(self, profile, *, partner='', area='', speaker='', npc_words='', recent=()):
        ScriptedInterjectClient.calls.append(dict(speaker=speaker, partner=partner, npc_words=npc_words))
        return dict(
            whisper=f'Careful, {partner} — {speaker} is holding more back than he is telling.',
            delivery='low urgent whisper, close beside them',
            thought=f'{speaker} is weighing whether he can trust us.',
        )

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-interject-bot'
    run.mkdir(parents=True)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults, spoken_tts = [], [], []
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
        'speaks_first': 'sometimes',
        'background': True,
        'tts': True,
    })
    profile.set_sheet(sheet('Dessa'))
    profile.mark_introduced()

    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedInterjectClient)
    controller.chance = lambda: 0.99
    controller.last_life = float('inf')
    controller.last_spoken = time.monotonic() + 3600  # block ordinary idle speak-first so only interject fires

    orig_speak = controller.voice.speak_line

    def spy_speak(prof_store, text, *, delivery='', inner=None, used_ids=()):
        spoken_tts.append(dict(text=text, delivery=delivery))

    controller.voice.speak_line = spy_speak

    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 InterjectHost')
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
        bridge.where_in_journey()
        tick()

        # Spawn Carth (`p_carth`) and start a real canon `.dlg` conversation without autoskipping!
        host.cmd('spawncompanion p_carth 1')
        run_until(lambda: any('Carth' in p for p in ((controller.snapshot().get('context') or {}).get('party_with_you') or [])),
                  10, advance=False)
        host.cmd('autoskipenable 0')
        st_party = host.state('dumpstate 60')
        carth_id = next((p.get('id') for p in st_party.get('party', []) if 'Carth' in str(p.get('name') or '')), None)
        if carth_id:
            host.cmd(f'click {carth_id} now')
            time.sleep(0.5)
        if not host.state('dumpstate').get('conversation'):
            host.cmd('startconversation k_hcar_dialog')
            time.sleep(0.5)

        # Advance until Carth has a line >= 40 chars on screen and let `interject.tick_interject` react while conversation stays open!
        whisper_sec = None
        began = time.monotonic()
        while time.monotonic() - began < 18:
            sd = host.state('dumpstate')
            conv = sd.get('conversation') or {}
            txt = ' '.join(str(conv.get('text') or '').split())
            bridge.where_in_journey()
            controller.last_observe = 0
            tick()
            if spoken_tts:
                whisper_sec = round(time.monotonic() - began, 1)
                break
            if conv and len(txt) < 40:
                if conv.get('entryEnded') and conv.get('replies'):
                    host.cmd('pickreply 0')
                else:
                    host.cmd('skipentry')
            time.sleep(0.2)

        sd_after = host.state('dumpstate')
        conv_still_open = sd_after.get('screen') == 'conversation' and bool(sd_after.get('conversation'))
        chat_lines = bridge.host.cmd('coopchat 30').get('output', [])

        check('companion whispers aside during active canon NPC conversation without closing or hijacking dialogue camera',
              whisper_sec is not None
              and conv_still_open
              and len(ScriptedInterjectClient.calls) == 1
              and '_' not in ScriptedInterjectClient.calls[0]['speaker'],
              dict(whisper_sec=whisper_sec, conv_still_open=conv_still_open,
                   dialog=(sd_after.get('conversation') or {}).get('dialog'),
                   call=ScriptedInterjectClient.calls[0] if ScriptedInterjectClient.calls else None))

        check('whispered reaction plays via voice TTS and appears in co-op chat',
              len(spoken_tts) == 1
              and 'whisper' in spoken_tts[0]['delivery']
              and any('(whispers)' in ln for ln in chat_lines),
              dict(tts=spoken_tts, chat_tail=chat_lines[-3:]))

        rec_entries = [
            e for e in controller._memory().select(kinds=('said_self',), limit=10)
            if (e.get('source') or {}).get('interject') is True
        ]
        check('whispered aside is recorded in journey memory (record.py) with speaker & partner context',
              len(rec_entries) == 1 and 'whispered:' in rec_entries[0]['text'],
              dict(entries=rec_entries))

        # Tick 5 more times on the same & next dialogue entries — cooldown and deduplication must prevent a second call!
        for _ in range(5):
            controller.last_observe = 0
            tick()
            time.sleep(0.15)
        check('deduplication & 75s cooldown prevent whisper spam and produce zero tick faults',
              len(ScriptedInterjectClient.calls) == 1 and not faults,
              dict(total_calls=len(ScriptedInterjectClient.calls), faults=faults))

    finally:
        controller.voice.speak_line = orig_speak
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
