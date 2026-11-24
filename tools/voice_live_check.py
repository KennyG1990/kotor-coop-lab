"""Live Player2 check for F12 (`voice.py`): spoken companion voice (TTS, Roadmap Row 12) and microphone speech (STT).

Runs on Player2's default model (`gpt-oss-120b` when `--profile` is omitted), judges with `--judge-profile kotorhaiku`,
and verifies real Player2 `/v1/tts/voices`, `/v1/tts/speak` (`play_in_app=False` MP3 synthesis), `/v1/tts/stop`, and
`/v1/stt/start` + `/v1/stt/stop` contracts. Honors the 1,000-joule stop floor.
"""
import argparse
import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from inner_live_check import verdict  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import voice  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

DELIVERY_VERDICT = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'concise_vocal_delivery_note_matching_reply_and_character_voice',
            'empty_off_tone_or_meta_game_jargon',
        ]),
    ),
)


def _is_mp3(raw_bytes):
    if not raw_bytes or len(raw_bytes) < 512:
        return False
    return raw_bytes[:3] == b'ID3' or (raw_bytes[0] == 0xFF and (raw_bytes[1] & 0xE0) == 0xE0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--profile', default=None)
    parser.add_argument('--judge-profile', default='kotorhaiku')
    args = parser.parse_args()

    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    balance = joules_balance()
    if balance is None:
        print('[BLOCKED] Player2 local app (127.0.0.1:4315) is not reachable; skipping live calls cleanly.')
        return 2
    if balance < 1000:
        raise RuntimeError(f'Stopping: joule balance ({balance}) is below the 1,000-joule stop line.')

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-voice-live'
    run.mkdir(parents=True, exist_ok=True)

    client = Player2Client(key, ai_profile=args.profile, root=run)
    judge = Player2Client(key, ai_profile=args.judge_profile)
    vclient = voice.VoiceClient()

    checks, samples = [], []

    def record(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:480]}", flush=True)

    try:
        # 1. Live /v1/tts/voices catalog + deterministic casting + multi-companion deduplication
        voices = vclient.list_voices(key)
        dessa_store = ProfileStore(run / 'dessa.json')
        dessa_store.configure({'game_client_id': key, 'tts': True})
        s_dessa = sheet('Dessa')
        s_dessa['identity'].update(name='Dessa', homeworld='Corellia', voice='Low, clipped Corellian medic cadence.')
        dessa_store.set_sheet(s_dessa)
        dessa_store.mark_introduced()

        kira_prof = dict(dessa_store.snapshot(), name='Kira')
        vex_sheet = sheet('Vex')
        vex_sheet['identity'].update(name='Vex', homeworld='Nar Shaddaa', voice='Rough streetwise freighter drawl.')
        vex_prof = dict(
            name='Vex',
            sheet=vex_sheet,
            build=dict(class_name='scoundrel', gender='male', skill_priority=['security']),
        )

        v_dessa = voice.pick_voice(voices, dessa_store.snapshot())
        v_kira = voice.pick_voice(voices, kira_prof, used_ids=[v_dessa['id']] if v_dessa else ())
        v_vex = voice.pick_voice(voices, vex_prof)
        record(
            'live /v1/tts/voices catalog casts distinct gender- and accent-matched voices across companions',
            len(voices) >= 4
            and v_dessa is not None and v_kira is not None and v_vex is not None
            and v_dessa['gender'] == 'female'
            and v_vex['gender'] == 'male'
            and v_dessa['id'] != v_kira['id'],
            dict(catalog_count=len(voices), dessa=v_dessa, kira=v_kira, vex=v_vex),
        )

        # 2. Live gpt-oss-120b reply with per-line `delivery` + live /v1/tts/speak MP3 synthesis + /v1/tts/stop
        ctx = dict(
            connected=True,
            actions_allowed=True,
            fighting=False,
            module='tar_m02aa',
            leader=dict(id=1, name='Kaela', hp=18, maxhp=40),
            own=dict(id=2, name='Dessa', hp=36, maxhp=36),
            nearby=[dict(id=12, type='door', name='Standard Door', locked=True)],
        )
        decision = client.decide(
            dessa_store.snapshot(),
            'Sith patrols are sweeping the hall outside and I took a blaster bolt—keep your voice down.',
            ctx,
        )
        answered_model = client.last_model
        delivery = decision.get('delivery') or ''
        instructions = voice.compose_instructions(
            dessa_store.snapshot(),
            delivery=delivery,
            inner=decision.get('inner'),
        )
        v1 = verdict(
            judge,
            DELIVERY_VERDICT,
            'Judge whether the companion produced a concise, natural vocal delivery note (3-8 words of tone/volume/pace, '
            'with zero JSON/meta/game jargon) fitting an urgent hushed moment.',
            f'Character voice: {s_dessa["identity"]["voice"]}\n'
            f'Reply: {decision["reply"]}\n'
            f'Delivery note: {delivery}\n'
            f'Composed TTS instructions: {instructions}',
        )
        judge_model = judge.last_model

        audio_b64 = vclient.speak(
            key,
            decision['reply'],
            voice_id=v_dessa['id'],
            gender=v_dessa['gender'],
            language=v_dessa['language'],
            instructions=instructions,
            play_in_app=False,
        )
        audio_bytes = base64.b64decode(audio_b64) if audio_b64 else b''
        stopped_ok = vclient.stop_speaking(key)
        samples.append(dict(
            reply=decision['reply'],
            delivery=delivery,
            instructions=instructions,
            mp3_bytes=len(audio_bytes),
            verdict=v1,
        ))
        record(
            'live gpt-oss-120b generates fitting per-line delivery note and /v1/tts/speak synthesizes valid MP3 audio',
            bool(delivery)
            and v1 == 'concise_vocal_delivery_note_matching_reply_and_character_voice'
            and _is_mp3(audio_bytes)
            and stopped_ok is True,
            dict(
                model=answered_model,
                judge=judge_model,
                delivery=delivery,
                reply=decision['reply'][:180],
                mp3_bytes=len(audio_bytes),
                stop_ok=stopped_ok,
                verdict=v1,
            ),
        )

        # 3. Live /v1/stt/start (with keyterms + timeout) & /v1/stt/stop lifecycle contract
        terms = voice.keyterms_for(dessa_store.snapshot(), partner='Kaela', context=ctx)
        stt_info = {}
        stt_contract_ok = False
        try:
            vclient.start_stt(key, keyterms=terms, timeout=10.0)
            time.sleep(0.6)
            heard = vclient.stop_stt(key)
            stt_contract_ok = isinstance(heard, str)
            stt_info = dict(status='started_and_stopped', heard=heard, keyterms_sent=len(terms))
        except voice.VoiceError as error:
            # On headless/no-mic hosts Player2 answers 409/503 with a microphone message (never 400/422 schema rejection).
            msg = str(error)
            low = msg.lower()
            no_device = any(w in low for w in ('mic', 'audio', 'input', 'device', 'record', 'transcrib'))
            stt_contract_ok = no_device and '422' not in low and '400' not in low
            stt_info = dict(status='graceful_no_mic_message', message=msg, keyterms_sent=len(terms))
        record(
            'live /v1/stt/start + /v1/stt/stop accepts StartSpeechToTextRequest (timeout + keyterms) cleanly',
            stt_contract_ok,
            stt_info,
        )
    except Player2Error as error:
        print(f'[OUTAGE/ERROR] {error}')
        return 2

    end_balance = joules_balance()
    report = dict(
        stamp=stamp,
        model=client.last_model,
        judge_model=judge.last_model,
        joules_before=balance,
        joules_after=end_balance,
        checks=checks,
        samples=samples,
    )
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f"\nvoice_live_check: {passed}/{len(checks)} passed (model={client.last_model}, judge={judge.last_model}, "
          f"joules={balance}->{end_balance}) -> {run / 'report.json'}")
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
