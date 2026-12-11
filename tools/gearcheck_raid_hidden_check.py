"""GEARCHECK-1 (#270) hidden-game check: a raid boss's lethal gear check kills everyone without its crafted ward.

Two hidden combined-galaxy clients reach level 50 on Taris and go to the boss's raid by way of the Ebon Hawk. There
one forges a Battle Cuirass (the chassis of that game) carrying the ward and wears it; Bare wears nothing of the kind.
The raid is put at the boss's stage and both stand near the boss. Then the check comes: the world warns of it, the
ground is marked, and 3 s later Bare dies and the warded player holds.

    --boss nihilus   Void: Force Hunger, Ravager (852nih, K2); Force resistance 22 (a Void-Warded Weave)
    --boss sion      Void: Pain Wave, Trayus stage 2 (907mal, K2)
    --boss malak     Stasis: Stasis Field, Star Forge stage 3 (sta_m45ad, K1); paralysis immunity (a Stasis Dampener)
    --boss malak_flame  Element (fire): Plasma Vent, Malak's second check (sta_m45ad, K1); fire resistance 10
                     (a Heat-Sink Weave)
    --boss zakkeg_stasis  Stasis: Paralysing Bellow, the Elder Dxun Zakkeg's second check (401dxn, K2)
    --boss storm_flame    Element (fire): Firestorm, the Storm Sovereign's second check (901mal, K2)
    --boss zakkeg    Precision: Goring Charge, the Elder Dxun Zakkeg, a world boss on Dxun (401dxn, K2);
                     critical-hit immunity (Crit Plating). The harness wounds the boss so its fight counts as begun.
    --boss storm     Element (lightning): Lightning Tempest, the Shattered Storm Sovereign, a world boss on Malachor
                     (901mal, K2); electrical resistance 10 (an Insulated Weave).

Robes need Jedi Defense, which these soldiers lack, so the Void ward goes on armour (the weave fits both).
Until the check lands, the harness tops up both players' health, so only the check decides who dies.

    python tools/gearcheck_raid_hidden_check.py --lab <main checkout with play/fork, test-install, games/k2> --boss <boss> --out <file.json>
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_combined_k1_k2_poc_harness as poc_h  # noqa: E402
import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    flashpoint as fp_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.crafting.catalog import CHASSIS_FRAMES  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

VOID = dict(kind='void', warded='Weave', item='Void-Warded Cuirass', ward='void-warded weave',
            threat='only a void-warded weave holds', props=[dict(kind='force_resistance', value=22)],
            gear='crafted Force resistance 22')
STASIS = dict(kind='stasis', warded='Damp', item='Stasis-Dampened Cuirass', ward='stasis dampener',
              threat='only a stasis dampener holds', props=[dict(kind='immunity', subtype='paralysis')],
              gear='a crafted stasis dampener')
LIGHTNING = dict(kind='lightning', warded='Wove', item='Insulated Cuirass', ward='insulated weave',
                 threat='only an insulated weave holds',
                 props=[dict(kind='damage_resistance', subtype='electrical', value=10)],
                 gear='crafted electrical resistance 10')
FLAME = dict(kind='flame', warded='Sink', item='Heat-Sunk Cuirass', ward='heat-sink weave',
             threat='only a heat-sink weave holds',
             props=[dict(kind='damage_resistance', subtype='fire', value=10)],
             gear='crafted fire resistance 10')
PRECISION = dict(kind='precision', warded='Plate', item='Crit-Plated Cuirass', ward='crit plating',
                 threat='only crit plating holds', props=[dict(kind='immunity', subtype='critical_hit')],
                 gear='crafted crit plating')
BOSSES = {
    'nihilus': dict(VOID, name='Darth Nihilus', zone='raid_ravager', module='852nih', game='k2', raid='Ravager',
                    seed=2703, manager='RavagerRaidEncounterManager', stage=3, check_attr='void_check',
                    warning='NIHILUS_VOID_WARNING', label='Force Hunger', killed='tears the Force out of'),
    'sion': dict(VOID, name='Darth Sion', zone='raid_trayus', module='907mal', game='k2', raid='Trayus', seed=2704,
                 manager='TrayusCoreRaidEncounterManager', stage=2, check_attr='void_check',
                 warning='SION_VOID_WARNING', label='Pain Wave', killed='wave of pain tears through'),
    'malak': dict(STASIS, name='Darth Malak', zone='raid_star_forge', module='sta_m45ad', game='k1', raid='Star Forge',
                  seed=2705, manager='StarForgeRaidEncounterManager', stage=3, check_attr='stasis_check',
                  hold=('flame_check',),
                  warning='MALAK_STASIS_WARNING', label='Stasis Field', killed='stasis field crushes'),
    'malak_flame': dict(FLAME, name='Darth Malak', zone='raid_star_forge', module='sta_m45ad', game='k1',
                        raid='Star Forge', seed=2708, manager='StarForgeRaidEncounterManager', stage=3,
                        check_attr='flame_check', hold=('stasis_check',), warning='MALAK_FLAME_WARNING',
                        label='Plasma Vent', killed='plasma vent burns through'),
    'zakkeg': dict(PRECISION, name='Elder Dxun Zakkeg', zone='401dxn', module='401dxn', game='k2',
                   raid='Dxun world boss', seed=2706, world=True, label='Goring Charge',
                   killed='goring charge finds the gap in'),
    'storm': dict(LIGHTNING, name='Shattered Storm Sovereign', zone='901mal', module='901mal', game='k2',
                  raid='Malachor world boss', seed=2707, world=True, label='Lightning Tempest',
                  killed='lightning tempest burns through'),
    'zakkeg_stasis': dict(STASIS, name='Elder Dxun Zakkeg', zone='401dxn', module='401dxn', game='k2',
                          raid='Dxun world boss', seed=2709, world=True, label='Paralysing Bellow',
                          killed='jaws close on'),
    'storm_flame': dict(FLAME, name='Shattered Storm Sovereign', zone='901mal', module='901mal', game='k2',
                        raid='Malachor world boss', seed=2711, world=True, label='Firestorm',
                        killed='firestorm burns through'),
}


def _gear_passes(boss: dict, profile: dict) -> bool:
    if boss['kind'] == 'void':
        return int(profile.get('check_fr') or 0) >= 22
    resist = {'lightning': 'electrical', 'flame': 'fire'}.get(boss['kind'])
    if resist:
        return int((profile.get('check_resist') or {}).get(resist) or 0) >= 10
    word = {'stasis': 'paralysis', 'precision': 'crit'}[boss['kind']]
    return word in (profile.get('check_passes') or [])


def _pump(cluster, seconds=1.0, step=0.16):
    end = time.monotonic() + float(seconds)
    while time.monotonic() < end:
        cluster.step_all()
        time.sleep(step)


def _entry(cluster, zone, name):
    net = cluster.shards[zone]['host'].state('netstatus') or {}
    return next((c for c in net.get('clients') or () if str((c.get('guest') or {}).get('name') or '') == name), None)


def _travel(cluster, ch, name, from_zone, to_zone, module, game):
    d = cluster.shards[from_zone]['daemon']
    d._travel_to_zone(name, to_zone, guest_entry=_entry(cluster, from_zone, name), bypass_cross_planet_check=True)
    return poc_h._wait_epoch_ready(cluster, ch, module, game, timeout=90.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--lab', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--boss', choices=sorted(BOSSES), required=True)
    args = ap.parse_args()
    boss = BOSSES[args.boss]
    zone = boss['zone']
    frame_name = f'{args.boss}-after-check.png'
    ARMOR = CHASSIS_FRAMES['armor'][f"{boss['game']}_resref"]   # the Battle Cuirass of the boss's game
    W = boss['warded']
    ROSTER = (dict(name=W, warded=True), dict(name='Bare', warded=False))
    lab = Path(args.lab).resolve()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-gearcheck-{args.boss}'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    checks, evidence, said, admin = [], {}, [], []

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False, default=str)[:500]}",
              flush=True)

    procs, logs, channels, cluster = [], [], [], None
    try:
        eset = eng_mod.engine_set(lab)
        iso_k1 = mmo_h._build_isolated_game_dir(lab / 'test-install', run / 'isolated-k1')
        iso_k2 = mmo_h._build_isolated_game_dir(lab / 'games' / 'k2', run / 'isolated-k2')
        port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= port <= 27045:
            port = eng_mod.available_port(socket.SOCK_DGRAM)
        cfg = sbx_srv.SandboxServerConfig(
            server_name=f"GEARCHECK-1 {boss['name']} check", port=port, max_players=4, galaxy_mode='combined', zone_id='tar_m02aa',
            bot_count=0, authoritative_vault=True, enforce_raid_level_gate=False, enforce_raid_attunement=False,
            shard_port_span=14, single_port_mux=False, boss_gear_checks=True,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=boss['seed'], loopback_only=True,
                                                    isolated_runtime=True, game_dir=iso_k1, k2_game_dir=iso_k2)
        gw = cluster.boot_gateway()
        for idx, spec in enumerate(ROSTER, 1):
            cdir = run / f'c{idx}'
            eng_mod.copy_runtime(eset['join'], cdir)
            _proc, ch = poc_h._launch_combined_client(cdir, iso_k1, iso_k2, spec['name'], f'127.0.0.1:{port}',
                                                      run / f'c{idx}', cluster, procs, logs, channels)
            spec['ch'], spec['dir'] = ch, cdir
            eng_mod.wait_for(ch.state, lambda st: st.get('state') == 'joined', timeout=40)
            if not (ch.state().get('guest') or {}).get('sent'):
                prof = ProfileStore(run / f'profile_c{idx}.json')
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({'name': spec['name'],
                                'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio}})
                eng_mod.create_guest(ch, prof.snapshot())
            poc_h._wait_epoch_ready(cluster, ch, 'tar_m02aa', 'k1', timeout=60.0)
            gw['host'].cmd(f"coopsandbox set_level {spec['name']} 50")
            _pump(cluster, 0.8)

        for spec in ROSTER:
            _travel(cluster, spec['ch'], spec['name'], 'tar_m02aa', 'ebo_m12aa', 'ebo_m12aa', 'k1')
        for spec in ROSTER:
            _travel(cluster, spec['ch'], spec['name'], 'ebo_m12aa', zone, boss['module'], boss['game'])
        _pump(cluster, 1.5)
        shard = cluster.shards[zone]
        daemon, host = shard['daemon'], shard['host']

        # The warded player forges and wears a Battle Cuirass of the boss's game (a K1-only chassis cannot be worn in
        # a K2 area; see #272), the way a player does: forge, then equip.
        for idx, spec in enumerate(ROSTER, 1):
            if not spec['warded']:
                continue
            payload = dict(resref=ARMOR, craft_id=f'tv{idx}{stamp[4:8]}{stamp[9:15]}',
                           name=f"{spec['name']}'s {boss['item']}", maker_mark=f"GEARCHECK-1 {boss['name']} check",
                           durability=100, flags=0, equip=False,
                           props=boss['props'])
            spec['forged'] = daemon._sandbox_op('forge_item', spec['name'], base64.b64encode(
                json.dumps(payload).encode('utf-8')).decode('ascii')) or {}
            _pump(cluster, 1.0)
            for _try in range(4):
                try:
                    spec['ch'].cmd(f'coopequip {ARMOR} 1')
                    break
                except Exception as e:  # noqa: BLE001
                    spec['equip_error'] = str(e)[-120:]
                    _pump(cluster, 1.0)
            _pump(cluster, 1.2)
        profiles = {}
        for spec in ROSTER:
            prof = daemon._sandbox_op('gear_profile', spec['name']) or {}
            profiles[spec['name']] = dict(check_fr=prof.get('check_force_resistance'), fr=prof.get('force_resistance'),
                                          check_passes=prof.get('check_passes'),
                                          check_resist=prof.get('check_damage_resistance'),
                                          resist=prof.get('damage_resistance'),
                                          forged=spec.get('forged'), equip_error=spec.get('equip_error'),
                                          equipment=(spec['ch'].state().get('sheet') or {}).get('equipment'))
        evidence['setup'] = profiles
        check(f"At {boss['raid']}, {W} has {boss['gear']} and Bare does not",
              _gear_passes(boss, profiles[W]) and not _gear_passes(boss, profiles['Bare']),
              profiles)
        real_say = daemon._say

        def heard(text, *a, **kw):
            said.append(str(text))
            return real_say(text, *a, **kw)
        daemon._say = heard
        real_admin = daemon._log_admin

        def admin_heard(text, *a, **kw):
            admin.append(str(text))
            return real_admin(text, *a, **kw)
        daemon._log_admin = admin_heard

        end = time.monotonic() + 15.0
        fp = None
        if boss.get('world'):
            end = time.monotonic() + 40.0
            while time.monotonic() < end and not (daemon.boss or {}).get('id'):
                cluster.step_all()
                time.sleep(0.15)
            bid = int((daemon.boss or {}).get('id') or 0)
            anchor = list((daemon.boss or {}).get('anchor') or (0.0, 0.0, 0.0))
            if (daemon.boss or {}).get('name') != boss['name']:
                raise RuntimeError(f"the world boss here is {(daemon.boss or {}).get('name')!r}")
        while not boss.get('world') and time.monotonic() < end and fp is None:
            cluster.step_all()
            fp = getattr(daemon, 'flashpoint', None)
            time.sleep(0.15)
        if boss.get('world'):
            pass
        elif not isinstance(fp, getattr(fp_mod, boss['manager'])):
            raise RuntimeError(f"the {boss['raid']} raid did not start: {type(fp).__name__}")
        elif boss['stage'] == 2:
            fp._start_stage2()            # Darth Sion holds the Core at the second stage
            _pump(cluster, 1.5)
            bid = int(fp.stage2_overseer_id or 0)
            base = fp._base()
            anchor = [base[0] + 7.0, base[1], base[2]]
        else:
            fp._start_stage3()
            _pump(cluster, 1.5)
            bid = int(fp.boss_id or 0)
            anchor = list((daemon.boss or {}).get('anchor') or fp._base())
        for i, spec in enumerate(ROSTER):
            ang = math.pi * i
            daemon._move_guest(spec['name'], (anchor[0] + 6.0 * math.cos(ang), anchor[1] + 6.0 * math.sin(ang), anchor[2]))
        _pump(cluster, 1.0)
        evidence['boss'] = dict(id=bid, name=boss['name'], anchor=anchor)
        check(f"{boss['name']} stands, and both players are by it", bid > 0 and all(
            _entry(cluster, zone, s['name']) for s in ROSTER), evidence['boss'])
        if boss.get('world'):
            # A world boss's checks start with its fight: wound it, with both players beside it.
            mhp = int((daemon.boss or {}).get('maxhp') or 0)
            daemon._sandbox_op('sethp', bid, max(1, mhp - 500))
            end = time.monotonic() + 15.0
            while time.monotonic() < end and not getattr(getattr(daemon, 'world_boss_checks', None), '_engaged', False):
                cluster.step_all()
                time.sleep(0.15)
            holder = getattr(daemon, 'world_boss_checks', None)
            if holder is None or not holder._checks:
                raise RuntimeError('the world boss checks did not start')
            gear_check = next(c for c in holder._checks if c.key == boss['kind'])
            for other in holder._checks:
                if other is not gear_check:
                    other.next_at = float('inf')     # only the check under test lands in the window
            warning_text = gear_check.warning
        else:
            holder = fp
            gear_check = getattr(fp, boss['check_attr'])
            warning_text = getattr(fp_mod, boss['warning'])
        check('The boss names the threat in plain words',
              any(boss['threat'] in s for s in said), [s for s in said if boss['ward'] in s][:3])

        # Bring the check now rather than waiting for its first delay, then let it land. The boss's other checks
        # wait, so only this one lands in the window.
        for attr in boss.get('hold') or ():
            getattr(holder, attr).next_at = float('inf')
        gear_check.next_at = 0.0
        warned_at = None
        end = time.monotonic() + 20.0
        while time.monotonic() < end:
            cluster.step_all()
            if warned_at is None and any(warning_text in s for s in said):
                warned_at = time.monotonic()
            if holder.last_check:
                break
            for spec in ROSTER:
                g = (_entry(cluster, zone, spec['name']) or {}).get('guest') or {}
                if g.get('id') and 0 < int(g.get('hp') or 0) < int(g.get('maxhp') or 0):
                    try:
                        daemon._sandbox_op('sethp', int(g['id']), int(g['maxhp']))
                    except RuntimeError:
                        pass
            time.sleep(0.15)
        landed_at = time.monotonic()
        _pump(cluster, 1.0)
        result = dict(holder.last_check or {})
        dead = {}
        for spec in ROSTER:
            try:
                dead[spec['name']] = bool((daemon._sandbox_op('gear_profile', spec['name']) or {}).get('dead'))
            except RuntimeError:
                dead[spec['name']] = None
        evidence['check'] = dict(result=result, dead=dead,
                                 warning_lead_s=round(landed_at - warned_at, 2) if warned_at else None)
        check(f"{boss['label']} is warned about 3 s ahead, then kills Bare and {W} holds",
              result.get('killed') == ['Bare'] and result.get('protected') == [W]
              and dead == {W: False, 'Bare': True}
              and warned_at is not None and 2.5 <= landed_at - warned_at <= 5.0, evidence['check'])
        frame = mmo_h._capture_png(ROSTER[0]['ch'], ROSTER[0]['dir'], f'{args.boss}_check', run / frame_name)
        evidence['frame'] = frame
        check(f'A frame of the fight was captured from {W}',
              int(frame.get('bytes') or 0) > 25000 and max(frame.get('mean_rgb') or [0]) > 12, frame)
        lines = [s for s in said if any(w in s for w in (boss['ward'], boss['killed'], 'holds firm',
                                                         'hold firm', 'Store-bought'))]
        evidence['said'] = lines
        evidence['admin'] = [a for a in admin if a.startswith('[CHECK]')]
        check('Players hear plain lines; admins get the [CHECK] lines with names',
              len(lines) >= 3 and not [s for s in lines if s.startswith('[')] and len(evidence['admin']) >= 2,
              dict(said=lines, admin=evidence['admin']))
    finally:
        for ch in channels:
            try:
                ch.cmd('quit')
            except Exception:
                pass
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception:
                pass
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for f in logs:
            f.close()
    passed = sum(c['passed'] for c in checks)
    out = dict(spec='GEARCHECK-1 (#270)', boss=f"{boss['name']} ({boss['raid']})", check=boss['kind'].title() + f" ({boss['gear']})",
               date=stamp[:8], tool=f'tools/gearcheck_raid_hidden_check.py --boss {args.boss}', run=stamp,
               zone=f"{zone} ({boss['module']}, combined)",
               passed=passed, failed=len(checks) - passed, checks=checks,
               evidence={k: v for k, v in evidence.items() if k != 'frame'}, frames=[frame_name])
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
