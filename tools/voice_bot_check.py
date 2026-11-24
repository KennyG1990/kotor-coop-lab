"""Bot check: F12 spoken companion voice (TTS) and microphone speech (STT) in a hidden KotOR game (0 Player2 calls).

Verifies end-to-end mechanics against a real hidden KotOR Free Mode host + guest and a local loopback HTTP voice server:
  1. Clicking the companion opens the conversation screen and dispatches `GET /v1/tts/voices` + `POST /v1/tts/speak`
     with a female British voice (`Eleanor`) and `AdvancedVoice.instructions` carrying her vocal style + line delivery.
  2. `[How we work together]` page 3 exposes `Speaking aloud` and `Speaking to them by microphone` within the 7-row cap,
     and toggling `Speaking to them by microphone` flips `stt=True`.
  3. `[Speak or type something else]` stops active TTS (`POST /v1/tts/stop`), starts microphone capture
     (`POST /v1/stt/start` with `timeout=30.0` and Star Wars + companion `keyterms`), and opens the listening screen.
  4. `[Send what I said]` calls `POST /v1/stt/stop`, feeds the recognized speech into the conversation screen, speaks
     the companion's reply aloud, and `That's all for now.` stops TTS cleanly with zero controller faults.
"""
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from companion_launch_bot_check import Soft  # noqa: E402
from smoke_reone import gameplay  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import talk, voice  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, discard_engine_copy, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'
SPOKEN_INPUT = 'Check whether the corridor ahead is clear.'

MOCK_VOICES = [
    dict(id='v-us-f1', name='Claire', gender='female', language='american_english'),
    dict(id='v-gb-f1', name='Eleanor', gender='female', language='british_english'),
    dict(id='v-us-m1', name='Caleb', gender='male', language='american_english'),
    dict(id='v-gb-m1', name='Arthur', gender='male', language='british_english'),
]

OPTIONS = [
    dict(label='Ask how she is holding up', line='How are you holding up after the crash?', attempt='none', hard='easy'),
    dict(label='Keep eyes on the door', line='Watch that door for a second.', attempt='none', hard='easy'),
    dict(label='Stay sharp', line='Stay sharp, we are moving soon.', attempt='none', hard='easy'),
]


class ScriptedVoiceMind:
    seen_messages = []

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        ScriptedVoiceMind.seen_messages.append(message)
        reply = (
            'Corridor looks quiet from here, but keep your blaster out.'
            if 'corridor' in message.lower()
            else 'Still in one piece. Say the word when we move.'
        )
        out = dict(
            reply=reply,
            delivery='low, crisp, watchful',
            inner=dict(thought='Alert.', landed='pleased', trust='same'),
            intent=dict(kind='keep', target_id=None, skill=None),
            then=[],
            task=None,
            build=None,
            remember=[],
        )
        if talk:
            out['options'] = [dict(o) for o in OPTIONS]
        return out

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def start_mock_voice_server():
    calls = []
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _record_and_reply(self, code, payload):
            length = int(self.headers.get('Content-Length') or '0')
            raw = self.rfile.read(length) if length > 0 else b''
            body = json.loads(raw.decode('utf-8')) if raw else None
            with lock:
                calls.append(dict(
                    method=self.command,
                    path=self.path,
                    headers={k.lower(): v for k, v in self.headers.items()},
                    body=body,
                ))
            encoded = json.dumps(payload).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_GET(self):
            if self.path == '/v1/tts/voices':
                self._record_and_reply(200, dict(voices=MOCK_VOICES))
            else:
                self._record_and_reply(404, dict(message='not found'))

        def do_POST(self):
            if self.path == '/v1/tts/speak':
                self._record_and_reply(200, dict(data=''))
            elif self.path == '/v1/tts/stop':
                self._record_and_reply(200, {})
            elif self.path == '/v1/stt/start':
                self._record_and_reply(200, {})
            elif self.path == '/v1/stt/stop':
                self._record_and_reply(200, dict(text=SPOKEN_INPUT))
            else:
                self._record_and_reply(404, dict(message='not found'))

    srv = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv, calls, lock


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-voice-bot'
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

    srv, http_calls, http_lock = start_mock_voice_server()
    base_url = f'http://127.0.0.1:{srv.server_port}/v1'
    vclient = voice.VoiceClient(base_url=base_url)

    profile = ProfileStore(run / 'profile.json')
    profile.configure({
        'game_client_id': GAME_ID,
        'long_memory': 'keyword',
        'reads_you': 'words',
        'equipment': 'player',
        'level_ups': 'player',
        'heals': False,
        'speaks_first': 'never',
        'tts': True,
        'stt': False,
    })
    s = sheet('Dessa')
    s['identity'].update(name='Dessa', homeworld='Corellia', voice='Crisp, clipped Corellian cadence.')
    profile.set_sheet(s)
    profile.mark_introduced()

    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedVoiceMind, voice_client=vclient)
    controller.chance = lambda: 0.99
    controller.last_life = float('inf')

    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 VoiceHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        def calls_of(path):
            with http_lock:
                return [dict(c) for c in http_calls if c['path'] == path]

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

        # 1. Click companion -> opens conversation screen + speaks via /v1/tts/speak!
        host.cmd(f'click {body} now')
        run_until(lambda: choosing(2) and len(calls_of('/v1/tts/speak')) >= 1, 20)
        speaks = calls_of('/v1/tts/speak')
        first_speak = speaks[0]['body'] if speaks else {}
        inst = ((first_speak.get('advanced_voice') or {}).get('instructions')) or ''
        check(
            'opening conversation casts Corellian female voice and dispatches /v1/tts/speak with delivery instructions',
            len(speaks) >= 1
            and first_speak.get('voice_ids') == ['v-gb-f1']
            and first_speak.get('play_in_app') is True
            and first_speak.get('speed') == 1.0
            and 'low, crisp, watchful' in inst,
            dict(voice_ids=first_speak.get('voice_ids'), instructions=inst, text=first_speak.get('text')),
        )

        # 2. Navigate [How we work together] -> page 3 -> enable Speaking to them by microphone (`stt=True`)!
        cur_opened = host.state('talkstate').get('opened', 2)
        pick(talk.HOW_WE_WORK)
        run_until(lambda: choosing(cur_opened + 1), 15)
        for _ in range(2):
            cur_opened = host.state('talkstate').get('opened', 3)
            pick(talk.SETTINGS_MORE)
            run_until(lambda: choosing(cur_opened + 1), 15)
        page3_rows = labels()
        cur_opened = host.state('talkstate').get('opened', 5)
        pick('Speaking to them by microphone:')
        run_until(lambda: choosing(cur_opened + 1) and profile.snapshot().get('stt') is True, 15)
        cur_opened = host.state('talkstate').get('opened', 6)
        pick(talk.BACK)
        run_until(lambda: choosing(cur_opened + 1), 15)
        # Re-open fresh exchange so stt=True renders [Speak or type something else]
        cur_opened = host.state('talkstate').get('opened', 7)
        pick('Ask how she is holding up')
        run_until(lambda: choosing(cur_opened + 1), 20)
        main_rows = labels()
        check(
            'in-game [How we work together] toggles microphone speech on within 7-row cap and shows [Speak or type something else]',
            len(page3_rows) <= talk.ROWS
            and profile.snapshot().get('stt') is True
            and any(r.startswith(voice.SPEAK_OR_TYPE) for r in main_rows),
            dict(page3_rows=page3_rows, main_rows=main_rows),
        )

        # 3. Pick [Speak or type something else] -> stops TTS, starts /v1/stt/start with keyterms, opens listening screen!
        stops_before = len(calls_of('/v1/tts/stop'))
        cur_opened = host.state('talkstate').get('opened', 8)
        pick(voice.SPEAK_OR_TYPE)
        run_until(lambda: choosing(cur_opened + 1) and len(calls_of('/v1/stt/start')) >= 1, 15)
        stt_starts = calls_of('/v1/stt/start')
        stt_body = stt_starts[-1]['body'] if stt_starts else {}
        listen_rows = labels()
        check(
            'picking [Speak or type something else] stops active TTS, starts /v1/stt/start with keyterms, and opens listening rows',
            len(calls_of('/v1/tts/stop')) > stops_before
            and len(stt_starts) >= 1
            and stt_body.get('timeout') == 30.0
            and 'Dessa' in (stt_body.get('keyterms') or [])
            and any(r.startswith(voice.SEND_SPOKEN) for r in listen_rows),
            dict(stt_timeout=stt_body.get('timeout'), sample_keyterms=(stt_body.get('keyterms') or [])[:6], listen_rows=listen_rows),
        )

        # 4. Pick [Send what I said] -> /v1/stt/stop -> companion answers spoken input on screen & via TTS!
        speaks_before = len(calls_of('/v1/tts/speak'))
        cur_opened = host.state('talkstate').get('opened', 9)
        pick(voice.SEND_SPOKEN)
        run_until(
            lambda: len(calls_of('/v1/stt/stop')) >= 1
            and len(calls_of('/v1/tts/speak')) > speaks_before
            and choosing(cur_opened + 2),
            20,
        )
        last_speak = calls_of('/v1/tts/speak')[-1]['body']
        stops_before_leave = len(calls_of('/v1/tts/stop'))
        pick(talk.LEAVE)
        run_until(lambda: len(calls_of('/v1/tts/stop')) > stops_before_leave, 10)
        check(
            '[Send what I said] transcribes speech into conversation screen, speaks reply aloud, and stops TTS on leave with 0 faults',
            SPOKEN_INPUT in ScriptedVoiceMind.seen_messages
            and 'Corridor looks quiet' in (last_speak.get('text') or '')
            and len(calls_of('/v1/tts/stop')) > stops_before_leave
            and not faults,
            dict(seen_last=ScriptedVoiceMind.seen_messages[-1:], spoken_reply=last_speak.get('text'), faults=faults[:3]),
        )
    finally:
        controller.voice.close(GAME_ID)
        controller.close_memory()
        bridge.close()
        srv.shutdown()
        srv.server_close()
        for sub in ('host', 'guest'):
            if (run / sub).is_dir():
                try:
                    discard_engine_copy(run / sub)
                except Exception:
                    pass

    detail['faults'] = faults
    (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f"\nvoice_bot_check: {passed}/{len(checks)} passed -> {run / 'report.json'}")
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
