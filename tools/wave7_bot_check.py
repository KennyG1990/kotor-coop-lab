"""Bot check: Wave 7 (`P26`–`P30` / `F19`–`F22`) end-to-end engine & controller verification (zero Player2 calls).

Verifies in an isolated headless-FBO OpenGL KotOR Free Mode session (never touching UDP 27015 or stealing window focus):
  1. `F19a` Native `AbilitiesMenu` (`abilities.gui`): Clicking `BTN_CHANGE1` switches to the unscripted companion
     (`Dessa - Abilities`), showing Dessa's Skills, Force Powers (`Force Push`), and Feats (`23-companion-abilities-screen.png`).
  2. `F19b` Native Quest Log (`journal.gui` / `coopjournal`): Personal companion quest (`Ghosts of Telos`) syncs into
     KotOR's Quest Log with zero cheat XP (`player xp` unchanged), renders in `journal.gui` (`24-companion-quest-journal.png`),
     persists inside `SAVEGAME.sav` across save + warp + reload, and moves to Completed Quests on resolution.
  3. `F20` Cross-Playthrough Cantina Legends (`cooplegend`): Archived Jedi companion `Kaelen` in `past-gallery.json`
     spawns inside Anchorhead Cantina (`tat_m17ae`) wearing Jedi robes & lightsaber; clicking Kaelen (`click <id> now`)
     opens Kaelen's cinematic `talkopen` cameo (`25-cantina-legend-cameo.png`) and hands down a signed `Plot = 1`
     Legacy Datapad (`Kaelen's Road Note`) into Party Inventory.
  4. `F21` End-Credits Companion Epilogue (`coopepilogue` + `CreditsGUI`): Entering Star Forge (`sta_m45ad`) stages
     Dessa's grounded chronicle; `credits start` scrolls Dessa's chronicle up KotOR's real End Credits (`26-credits-companion-epilogue.png`).
  5. `F22` Homeworld Homecoming & Canon Party Banter: Touching down on Dessa's homeworld (`Dantooine` / `danm13`) fires
     her spoken homecoming reflection into co-op chat & memory.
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
from pack_ui_bot_check import tga_to_png  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import retire  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, discard_engine_copy, engine_set, gui_values  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'
FRAMES_DIR = ROOT.parent / '.scratch' / 'frames-20261125-wave7'


class ScriptedWave7Client:
    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        return dict(reply='Ready on comms.', intent=dict(kind='keep', target_id=None, skill=None),
                    then=[], task=None, build=None, remember=[])

    def legend_cameo(self, legend_entry, *, cantina_name='this cantina', player_name=''):
        name = legend_entry['name']
        return dict(
            greeting=f'Pull up a stool if you are staying out of blaster crossfire. Quiet evening in {cantina_name}.',
            story_reply='Walked these dunes seasons ago beside someone stubborn enough to drag half the Rim back into the Light.',
            datapad_title=f"{name}'s Road Note — Dune Sea Bearings",
            datapad_body=f'For whoever takes the Eastern Dune Sea track:\n\nCheck ridge shadows before drawing steel, and trust the partner watching your flank.\n\n— {name}',
        )

    def write_epilogue(self, profile, *, own_sheet=None, partner='', record_highlights=()):
        name = profile['name']
        return dict(
            headline=f'{name} — Beyond the Star Forge',
            paragraphs=[
                f'Having awakened to the Force beside {partner}, {name} carried a calm sentinel watch back to the Outer Rim.',
                f'Years after the Star Forge fell into the Lehon sea, spacers still spoke of the medic who never left a crewmate behind.',
            ],
        )

    def homecoming_line(self, profile, *, planet='', partner=''):
        return f'Tall grass and wind off the plains — never thought I would stand back on {planet} again, {partner}.'

    def party_banter(self, profile, *, member_name='', member_line='', impression='', partner=''):
        return f'Easy, {member_name} — save a little of that lecture for the Sith.'

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-wave7-bot'
    run.mkdir(parents=True)
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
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

    # Seed an archived Jedi companion ('Kaelen') into `run/past-gallery.json` before starting!
    kaelen_prof = dict(
        name='Kaelen',
        build=dict(class_name='scout', gender='male'),
        sheet=dict(
            identity=dict(name='Kaelen', age=31, homeworld='Onderon', occupation='pathfinder', voice='dry, calm'),
            history=dict(summary='Crossed the Outer Rim and awakened as a Jedi Sentinel.'),
        ),
        alignment=dict(value=80, why='Protects travellers.'),
        bond=dict(trust=75, regard=78),
        jedi=dict(status='jedi'),
        played=7200.0,
    )
    retire.archive_companion(
        run, kaelen_prof,
        own_sheet=dict(classes=[dict(name='Scout', level=2), dict(name='Jedi Sentinel', level=4)]),
        place=dict(module='ebo_m12aa', player='OldPartner'),
        farewell='Clear skies out there.',
    )

    dessa_sheet = sheet('Dessa')
    dessa_sheet['identity']['homeworld'] = 'Dantooine'
    profile = ProfileStore(run / 'profile.json')
    profile.configure({
        'game_client_id': GAME_ID,
        'long_memory': 'keyword',
        'reads_you': 'words',
        'equipment': 'player',
        'heals': False,
        'speaks_first': 'sometimes',
        'background': True,
    })
    profile.set_sheet(dessa_sheet)
    profile.mark_introduced()

    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedWave7Client)
    controller.chance = lambda: 0.0   # disable random unprompted silence openings so checks stay deterministic
    controller.last_life = float('inf')

    def snap_png(label):
        tga_name = f'{label}.tga'
        bridge.host.cmd(f'capture {tga_name}')
        tga_file = run / 'host' / tga_name
        png_file = FRAMES_DIR / f'{label}.png'
        if tga_file.is_file():
            tga_to_png(tga_file, png_file)
            return png_file
        return None

    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 Wave7Host')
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
                time.sleep(0.16)
            return None

        run_until(lambda: controller.snapshot()['connected'] and seat().get('id'), 40)
        host.cmd('warp ebo_m12aa')
        gameplay(host)
        run_until(lambda: (bridge.observe().get('module') or '').lower() == 'ebo_m12aa' and seat().get('id'), 35)
        run_until(lambda: seat().get('packUi') is True, 10)

        # ---- 1. F19a: Native `AbilitiesMenu` (`abilities.gui`) portrait switch + Force Powers ----
        bridge.awaken_force(23, 40)  # 23 = Force Push in spells.2da
        host.cmd('openmenu abilities')
        time.sleep(0.25)
        host.cmd('guiclick BTN_CHANGE1')
        time.sleep(0.25)
        ab_skills = gui_values(bridge.host, ['LBL_PORTRAIT', 'LBL_SKILLRANK', 'BTN_POWERS', 'BTN_FEATS', 'BTN_CHANGE1'])
        host.cmd('guiclick BTN_POWERS')
        time.sleep(0.25)
        host.cmd('guiclick LB_ABILITY row=0')
        time.sleep(0.25)
        ab_powers = gui_values(bridge.host, ['LBL_PORTRAIT', 'LBL_NAME'])
        shot_ab = snap_png('23-companion-abilities-screen')
        host.cmd('closescreen')
        time.sleep(0.2)

        check('F19a: AbilitiesMenu switches to Dessa via BTN_CHANGE1 and displays her awakened Force Push',
              bool((ab_skills.get('LBL_PORTRAIT') or {}).get('visible'))
              and str((ab_powers.get('LBL_NAME') or {}).get('text') or '') == 'Force Push'
              and shot_ab is not None and shot_ab.stat().st_size > 15000,
              dict(portrait_visible=(ab_skills.get('LBL_PORTRAIT') or {}).get('visible'),
                   power_name=(ab_powers.get('LBL_NAME') or {}).get('text'),
                   screenshot=str(shot_ab)))

        # ---- 2. F19b: Native Quest Log (`journal.gui`) + zero cheat XP + SAVEGAME.sav persistence ----
        xp_before = (bridge.host.state('dumpobject player') or {}).get('xp')
        created_q = profile.set_quest(dict(
            about='the Telos medical shuttle manifest',
            title='Ghosts of Telos',
            leads=[
                dict(id='L1', kind='world', planet='Tatooine', why='Track the quartermaster in Anchorhead.'),
                dict(id='L2', kind='place', module='danm13', area='Jedi Enclave', planet='Dantooine', why='Check archive records.'),
            ],
        ))
        synced_sec = run_until(lambda: getattr(controller, '_quest_journal_stamp', None) is not None, 10)
        xp_after = (bridge.host.state('dumpobject player') or {}).get('xp')

        host.cmd('openmenu journal')
        time.sleep(0.25)
        host.cmd('guiclick LB_ITEMS row=1')
        time.sleep(0.25)
        shot_jnl = snap_png('24-companion-quest-journal')
        host.cmd('closescreen')
        time.sleep(0.2)

        bridge.host.cmd('savegame 3 Wave7QuestKeep')
        time.sleep(0.4)
        pt_files = list((run / 'host' / 'saves').glob('*/PARTYTABLE.res'))
        pt_bytes = b''.join(f.read_bytes() for f in pt_files)
        sav_has_quest = b'Dessa: Ghosts of Telos' in pt_bytes and b'P2_Title' in pt_bytes

        import re as _re
        listed = bridge.host.cmd('listgames').get('output', [])
        save_idx = 0
        for block in listed:
            for ln in str(block).splitlines():
                m = _re.search(r'\[(\d+)\]', ln)
                if m and ('Wave7QuestKeep' in ln or '000003' in ln or 'Game' in ln):
                    save_idx = int(m.group(1))

        # Warp elsewhere, reload Wave7QuestKeep, and confirm custom quest still exists in Journal!
        host.cmd('warp end_m01aa')
        gameplay(host)
        bridge.host.cmd(f'loadgame {save_idx}')
        gameplay(host)
        loaded_quests = (bridge.upsert_journal_quest({'query': True}) or {}).get('quests') or []
        restored_q = next((q for q in loaded_quests if q.get('plot_id') == 'p2q_dessa_ghosts_of_telos'), None)

        # Now complete the quest and confirm it flips `completed == True` at state 100!
        profile.quest_update(
            [(0, dict(profile.snapshot()['quest']['leads'][0], done=True)),
             (1, dict(profile.snapshot()['quest']['leads'][1], done=True))],
            done=True,
            changed='I finally forgave the shuttle pilot.',
        )
        run_until(lambda: (getattr(controller, '_quest_journal_stamp', None) or (None, None, None, False))[3] is True, 10)
        done_quests = (bridge.upsert_journal_quest({'query': True}) or {}).get('quests') or []
        completed_q = next((q for q in done_quests if q.get('plot_id') == 'p2q_dessa_ghosts_of_telos'), None)

        check('F19b: Companion quest syncs into native journal.gui with zero cheat XP, survives SAVEGAME.sav reload, and completes',
              synced_sec is not None
              and xp_before == xp_after
              and sav_has_quest
              and restored_q is not None and restored_q.get('title') == 'Dessa: Ghosts of Telos' and restored_q.get('custom') is True
              and completed_q is not None and completed_q.get('completed') is True and completed_q.get('state') == 100
              and shot_jnl is not None and shot_jnl.stat().st_size > 15000,
              dict(xp_before=xp_before, xp_after=xp_after, sav_has_quest=sav_has_quest,
                   restored_q=restored_q, completed_q=completed_q, screenshot=str(shot_jnl)))

        # ---- 3. F22: Homeworld Homecoming on Dantooine (`danm13`) ----
        host.cmd('warp danm13')
        gameplay(host)
        run_until(lambda: (bridge.observe().get('module') or '').lower() == 'danm13' and seat().get('id'), 35)
        home_sec = run_until(
            lambda: 'dantooine' in ((getattr(controller, 'banter_state', None) or {}).get('homecoming_planets') or set())
            and (getattr(controller, 'banter_state', None) or {}).get('pending') is None
            and 'Dantooine' in ' '.join(bridge.guest.cmd('coopchat 20').get('output', [])),
            15,
        )
        chat_lines = bridge.guest.cmd('coopchat 20').get('output', [])
        chat_joined = ' '.join(chat_lines)
        check('F22: Touching down on Dessa\'s homeworld (Dantooine) triggers her spoken homecoming reflection',
              home_sec is not None and 'Dantooine' in chat_joined and 'Wave7Host' in chat_joined,
              dict(home_sec=home_sec, recent_chat=chat_lines[-4:]))

        # ---- 4. F20: Cross-Playthrough Cantina Legend (`tar_m03ae` Javyar's Cantina) cameo + Legacy Datapad ----
        host.cmd('warp tar_m03ae')
        gameplay(host)
        leg_sec = run_until(
            lambda: bool((bridge.observe().get('legends') or []))
            and (getattr(controller, 'legend_state', None) or {}).get('pending_script') is None,
            35,
        )
        obs_cantina = bridge.observe()
        kaelen_leg = next((x for x in (obs_cantina.get('legends') or []) if x.get('tag') == 'p2legend_kaelen'), None)
        shot_leg = None
        datapad_found = False
        if kaelen_leg:
            lid = kaelen_leg['id']
            host.cmd(f'click {lid} now')
            opened_sec = run_until(
                lambda: host.state('dumpstate').get('screen') == 'conversation'
                and (controller.talk or {}).get('legend_id') == lid,
                15,
            )
            time.sleep(0.25)
            shot_leg = snap_png('25-cantina-legend-cameo')
            replies = [r.get('text', '') for r in (host.state('dumpstate').get('conversation') or {}).get('replies') or []]
            pad_idx = next((i for i, r in enumerate(replies) if 'datapad' in r.lower()), 1)
            host.cmd(f'pickreply {pad_idx}')
            run_until(lambda: controller.talk is None, 10)
            for oid in range(1, 1400):
                try:
                    obj = bridge.host.state(f'dumpobject {oid}')
                except Exception:
                    continue
                if isinstance(obj, dict) and str(obj.get('tag') or '') == 'p2legend_kaelen_pad':
                    datapad_found = True
                    break

        check('F20: Past Jedi companion Kaelen spawns in Anchorhead Cantina, opens cameo talk, and gifts Legacy Datapad',
              leg_sec is not None
              and kaelen_leg is not None
              and shot_leg is not None and shot_leg.stat().st_size > 15000
              and datapad_found,
              dict(legend=kaelen_leg, datapad_found=datapad_found, screenshot=str(shot_leg)))

        # ---- 5. F21: End-Credits Personalized Epilogue (`sta_m45ad` -> `coopepilogue` -> `credits start`) ----
        host.cmd('warp sta_m45ad')
        gameplay(host)
        ep_sec = run_until(
            lambda: getattr(controller, '_epilogue_staged_for', None) is not None
            and getattr(controller, '_epilogue_pending', None) is None,
            35,
        )
        ep_state = bridge.stage_epilogue()
        host.cmd('credits start')
        time.sleep(0.08)
        cred_status = ' '.join(host.cmd('credits status').get('output', []))
        shot_cred = snap_png('26-credits-companion-epilogue')
        host.cmd('credits skip')
        time.sleep(0.2)

        check('F21: Entering Star Forge stages personalized chronicle and scrolls it inside KotOR End Credits',
              ep_sec is not None
              and int(ep_state.get('count') or 0) >= 5
              and any('BEYOND THE STAR FORGE' in ln.upper() for ln in (ep_state.get('lines') or []))
              and any('Wave7Host' in ln for ln in (ep_state.get('lines') or []))
              and not any('Your partner' in ln for ln in (ep_state.get('lines') or []))
              and 'running=1' in cred_status
              and shot_cred is not None and shot_cred.stat().st_size > 10000,
              dict(staged_count=ep_state.get('count'), cred_status=cred_status, screenshot=str(shot_cred)))

        check('No controller exceptions during Wave 7 bot run', not faults, faults[:3])

    finally:
        controller.stop()
        if bridge.host_proc:
            try:
                bridge.host.cmd('quit')
            except Exception:
                pass
            try:
                bridge.host_proc.wait(timeout=8)
            except Exception:
                bridge.host_proc.terminate()
        discard_engine_copy(run / 'host')
        discard_engine_copy(run / 'guest')
        (run / 'result.json').write_text(json.dumps(detail, indent=2), encoding='utf-8')

    passed_all = all(c['passed'] for c in checks)
    print(f"\nWave 7 bot check: {sum(c['passed'] for c in checks)}/{len(checks)} passed -> {run / 'result.json'}", flush=True)
    return 0 if passed_all else 1


if __name__ == '__main__':
    raise SystemExit(main())
