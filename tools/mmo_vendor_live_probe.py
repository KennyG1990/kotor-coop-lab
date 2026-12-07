"""Live 2-Client Hidden `--dedicated` Engine Probe for `MARKET-1` & `MARKET-2`.

Tests real `engine.exe` clients + real dedicated gateway on `manm26aa` (visible=False, ephemeral UDP port != 27015,
REONE_COOP_LOOPBACK=1):
  1. Hub consignment vendor (`vc_manm26aa`) bound/registered -> client click opens `ModMenuScreen` (screenshot #1).
  2. `!vendor rent` + `!vendor consign` removes real engine item; Buyer purchases via live `ModMenuScreen` clicks -> owner collects net proceeds (`5%` commission sink) into live wallet.
  3. `!vendor buydeed` + `!vendor deploy v0001 stall 1` spawns visible Bazaar Vendor NPC (`p2legend_pv_v0001`) on both clients; Buyer clicks NPC -> `ModMenuScreen` (screenshot #2) & purchases stocked item.
  4. Anti-arbitrage NPC buyer purchases fairly priced item (`sold_npc`) and refuses overpriced item (`>= live_buy`).
  5. Stall expiry reap despawns Bazaar Vendor NPC cleanly across clients while preserving unsold item in owner's Vault.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    games as games_mod,
    mmo_vendors as vendors_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402

DEFAULT_BRAIN_DIR = Path(r'C:\Users\Moshi\.gemini\antigravity\brain\c1eab47f-b606-4466-bfe0-00e2542f8193')
ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (DEFAULT_BRAIN_DIR if DEFAULT_BRAIN_DIR.is_dir() else (ROOT / 'local' / 'artifacts')))
SHOT_CONSIGN = ARTIFACT_DIR / 'market1-consignment-menu.png'
SHOT_BAZAAR = ARTIFACT_DIR / 'market2-bazaar-vendor-npc.png'
REPORT_PATH = ROOT / 'validation' / '2026-12-06-market-1-2-vendor-trade-and-bazaar-stalls.json'


def _find_vendor_on_client(ch: eng_mod.Channel, rec: dict | None):
    if not isinstance(rec, dict):
        return None
    want_tag = str(rec.get('tag') or '').strip().lower()
    want_name = str(rec.get('name') or '').strip().lower()
    want_tpl = str(rec.get('tpl') or '').strip().lower()
    want_pos = rec.get('pos')
    want_hid = str(int(rec['id'])) if rec.get('id') else ''
    ds = ch.state('dumpstate 300') or {}
    nearby = [o for o in (ds.get('nearby') or ()) if isinstance(o, dict) and o.get('type') == 'creature']
    if want_hid:
        coop_map = ((ds.get('coop') or {}).get('replicas') or {}) if isinstance(ds.get('coop'), dict) else {}
        rep = coop_map.get(want_hid) if isinstance(coop_map, dict) else None
        local_id = int(rep.get('localId') or 0) if isinstance(rep, dict) else 0
        if local_id > 0:
            by_lid = next((o for o in nearby if int(o.get('id') or 0) == local_id), None)
            if by_lid is not None:
                return by_lid
    for obj in nearby:
        otag = str(obj.get('tag') or '').strip().lower()
        oname = str(obj.get('name') or '').strip().lower()
        if oname in ('merchantvex', 'shopperkira'):
            continue
        if (want_tag and otag == want_tag) or (want_name and oname == want_name):
            return obj
        if want_tpl and isinstance(want_pos, (list, tuple)) and len(want_pos) >= 2:
            opos = obj.get('pos')
            if isinstance(opos, (list, tuple)) and len(opos) >= 2:
                if abs(float(opos[0]) - float(want_pos[0])) <= 3.5 and abs(float(opos[1]) - float(want_pos[1])) <= 3.5:
                    return obj
    return None


def _wait_vendor_on_client(cluster, ch: eng_mod.Channel, rec: dict | None, *, want_present: bool = True, timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cluster.step_all()
        found = _find_vendor_on_client(ch, rec)
        if want_present and found is not None:
            return found
        if not want_present and found is None:
            return True
        time.sleep(0.2)
    return None if want_present else False


def _dismiss_menu(cluster, ch: eng_mod.Channel, timeout: float = 8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ds = ch.state('dumpstate') or {}
        if ds.get('screen') == 'in_game':
            return True
        if ds.get('screen') in ('in_game_menu', 'container', 'store'):
            try:
                ch.cmd('closescreen')
            except RuntimeError:
                pass
        if ds.get('paused'):
            try:
                ch.cmd('key Space')
            except RuntimeError:
                pass
        cluster.step_all()
        time.sleep(0.18)
    raise TimeoutError(f"Client menu did not return to in_game: {ch.state('dumpstate')}")


def _send_chat_and_pump(cluster, ch: eng_mod.Channel, msg: str, wait_sec: float = 1.2):
    ch.cmd(f'coopsay {msg}')
    mmo_h._pump_cluster(cluster, wait_sec)


def _live_inventory(daemon, guest_entry, name: str):
    res = daemon._sandbox_op('inventory', str(int(guest_entry['id'])))
    return int(res.get('credits') or 0), list(res.get('items') or ())


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-market-vendor-probe'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks: list[dict] = []

    def check(name: str, passed: bool, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:320]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    cluster = None
    shots = {}
    try:
        eset = eng_mod.engine_set(ROOT)
        src_game_dir = ROOT / 'test-install'
        iso_game_dir = mmo_h._build_isolated_game_dir(src_game_dir, run / 'isolated-game')

        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= udp_port <= 27030:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='Market Vendor Live Probe',
            port=udp_port,
            max_players=8,
            galaxy_mode=games_mod.default_mmo_galaxy_mode(ROOT),
            zone_id='manm26aa',
            bot_count=0,
            starting_credits=3000,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT,
            cluster_dir,
            cfg,
            seed=2026,
            loopback_only=True,
            isolated_runtime=True,
            game_dir=iso_game_dir,
        )
        gw = cluster.boot_gateway()
        gw_daemon = gw['daemon']
        gw_host = gw['host']

        client_defs = [
            dict(name='MerchantVex', tag='c1', class_name='soldier', gender='male'),
            dict(name='ShopperKira', tag='c2', class_name='scout', gender='female'),
        ]
        for spec in client_defs:
            cdir = run / spec['tag']
            spec['dir'] = cdir
            eng_mod.copy_runtime(eset['join'], cdir)
            ch = None
            for attempt in range(1, 3):
                cport = eng_mod.available_port(socket.SOCK_STREAM)
                cmd = build_client_args(
                    cdir / 'engine.exe',
                    iso_game_dir,
                    spec['name'],
                    f'127.0.0.1:{udp_port}',
                    visible=False,
                    control_port=cport,
                    resolution='1280x720',
                    galaxy_mode=cfg.galaxy_mode,
                    k1_dir=iso_game_dir,
                    k2_dir=cluster.k2_game_dir,
                )
                clog = Path(f"{run / spec['tag']}_{spec['name']}_a{attempt}.log").open('ab')
                log_files.append(clog)
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(cdir),
                    stdout=clog,
                    stderr=subprocess.STDOUT,
                    env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
                procs.append(proc)
                c_dl = time.monotonic() + 75.0
                while time.monotonic() < c_dl:
                    ch = mmo_h._try_channel(cport)
                    if ch is not None:
                        channels.append(ch)
                        break
                    if proc.poll() is not None:
                        break
                    cluster.step_all()
                    time.sleep(0.3)
                if ch is not None:
                    break
            if ch is None:
                raise TimeoutError(f"Client {spec['name']} failed control-port startup")
            spec['ch'] = ch
            last_st = {}
            join_deadline = time.monotonic() + 45.0
            while time.monotonic() < join_deadline:
                cluster.step_all()
                last_st = ch.state() or {}
                if last_st.get('state') == 'joined':
                    break
                time.sleep(0.25)
            if last_st.get('state') != 'joined':
                raise TimeoutError(f"Client {spec['name']} failed to join {udp_port}: state={last_st!r}")
            if not (last_st.get('guest') or {}).get('sent'):
                prof = ProfileStore(run / f"profile_{spec['tag']}.json")
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({
                    'name': spec['name'],
                    'build': {'class_name': spec['class_name'], 'gender': spec['gender'], 'skill_priority': prio},
                })
                eng_mod.create_guest(ch, prof.snapshot())
            eng_mod.wait_for(lambda c=ch: mmo_h._client_ready(c, 'manm26aa'), lambda ok: ok, timeout=55)
            mmo_h._pump_cluster(cluster, 0.7)

        c1, c2 = client_defs[0]['ch'], client_defs[1]['ch']
        mmo_h._pump_cluster(cluster, 1.0)
        net = gw_host.state('netstatus') or {}
        g_vex = gw_daemon._find_guest_by_name(net.get('clients'), 'MerchantVex')
        g_kira = gw_daemon._find_guest_by_name(net.get('clients'), 'ShopperKira')
        gw_daemon._sandbox_op('grant', str(int(g_vex['id'])), 0, 3000, '-')
        gw_daemon._sandbox_op('grant', str(int(g_kira['id'])), 0, 3000, '-')
        mmo_h._pump_cluster(cluster, 0.8)

        # 1. Verify hub consignment vendor is live & replicated to MerchantVex, open via real click, and capture frame
        cons_rec = gw_daemon.zone_consignment_vendor
        v_c1 = _wait_vendor_on_client(cluster, c1, cons_rec, timeout=18)
        check('consignment_vendor_live_in_manm26aa', bool(cons_rec and v_c1),
              dict(role=(cons_rec or {}).get('role'), name=(cons_rec or {}).get('name'),
                   tag=(cons_rec or {}).get('tag'), vanilla_bound=(cons_rec or {}).get('vanilla_bound')))
        vpos = cons_rec['pos']
        gw_daemon._move_guest('MerchantVex', gw_daemon._safe_point((vpos[0] - 1.6, vpos[1] - 1.6, vpos[2])))
        mmo_h._pump_cluster(cluster, 0.7)
        scr1 = mmo_h._open_terminal_menu(cluster, c1, int(v_c1['id']))
        time.sleep(0.35)
        shots['market1_menu'] = mmo_h._capture_png(c1, client_defs[0]['dir'], 'market1_consign_menu', SHOT_CONSIGN)
        check(
            'consignment_modmenu_opened_and_rendered',
            scr1 == 'in_game_menu'
            and shots['market1_menu']['bytes'] > 20000
            and max(shots['market1_menu']['mean_rgb']) > 5.0,
            dict(screen=scr1, shot=shots['market1_menu']),
        )
        _dismiss_menu(cluster, c1)

        # 2. MerchantVex buys a Vibroblade, rents consignment shelf (-100 cr), consigns it at 200 cr via real chat commands
        _send_chat_and_pump(cluster, c1, '!buy vibro 1')
        _send_chat_and_pump(cluster, c1, '!vendor rent')
        _send_chat_and_pump(cluster, c1, '!vendor consign g_w_vbroswrd01 200')
        stock1 = gw_daemon.vendor_mgr.browse_vendor_stock('hub_manm26aa')
        vex_cr_after_consign, vex_bag_after_consign = _live_inventory(gw_daemon, g_vex, 'MerchantVex')
        check(
            'shelf_rent_and_consign_removes_engine_item',
            len(stock1) == 1
            and stock1[0]['asking_price'] == 200
            and not any(it['resref'] == 'g_w_vbroswrd01' and not it.get('equipped') for it in vex_bag_after_consign),
            dict(stock=len(stock1), vex_credits=vex_cr_after_consign),
        )

        # 3. ShopperKira walks to hub vendor, opens ModMenuScreen, clicks Row 0 (Browse) -> Row 0 (Buy Vibroblade 200cr)
        v_c2 = _wait_vendor_on_client(cluster, c2, cons_rec, timeout=18)
        gw_daemon._move_guest('ShopperKira', gw_daemon._safe_point((vpos[0] + 1.6, vpos[1] - 1.6, vpos[2])))
        mmo_h._pump_cluster(cluster, 0.7)
        kira_cr_before, _ = _live_inventory(gw_daemon, g_kira, 'ShopperKira')
        scr_k1 = mmo_h._open_terminal_menu(cluster, c2, int(v_c2['id']))
        c2.cmd('guiclick BTN_GAMEPLAY')  # Row 0: Browse Consigned Stock
        mmo_h._pump_cluster(cluster, 0.8)
        c2.cmd('guiclick BTN_GAMEPLAY')  # Row 0: Buy 1. Vibroblade (200cr)
        mmo_h._pump_cluster(cluster, 0.9)
        _dismiss_menu(cluster, c2)
        kira_cr_after, kira_bag_after = _live_inventory(gw_daemon, g_kira, 'ShopperKira')
        ledger_vex = gw_daemon.vendor_mgr.get_owner_ledger('MerchantVex', vendor_id='hub_manm26aa')
        check(
            'shopper_bought_via_live_modmenu_and_commission_queued',
            scr_k1 == 'in_game_menu'
            and kira_cr_after == kira_cr_before - 200
            and any(it['resref'] == 'g_w_vbroswrd01' and not it.get('equipped') for it in kira_bag_after)
            and ledger_vex['accrued_credits'] == 190
            and ledger_vex['listings'][0]['status'] == 'sold_player',
            dict(kira_delta=kira_cr_before - kira_cr_after, accrued=ledger_vex['accrued_credits']),
        )

        # 4. MerchantVex collects +190 cr in person via !vendor collect
        vex_cr_pre_collect, _ = _live_inventory(gw_daemon, g_vex, 'MerchantVex')
        _send_chat_and_pump(cluster, c1, '!vendor collect hub_manm26aa')
        vex_cr_post_collect, _ = _live_inventory(gw_daemon, g_vex, 'MerchantVex')
        check(
            'owner_collected_consignment_earnings_live',
            vex_cr_post_collect == vex_cr_pre_collect + 190,
            dict(before=vex_cr_pre_collect, after=vex_cr_post_collect),
        )

        # 5. MARKET-2: MerchantVex buys Vendor Deed (750 cr) & deploys onto Bazaar Stall Pad #1 (500 cr) -> NPC visible on BOTH clients!
        _send_chat_and_pump(cluster, c1, '!vendor buydeed armorer Vex Armor Depot')
        _send_chat_and_pump(cluster, c1, '!vendor deploy v0001 stall 1')
        mmo_h._pump_cluster(cluster, 1.0)
        pv_rec = gw_daemon.zone_player_vendors.get('v0001')
        pv_c1 = _wait_vendor_on_client(cluster, c1, pv_rec, timeout=20)
        pv_c2 = _wait_vendor_on_client(cluster, c2, pv_rec, timeout=20)
        check(
            'player_vendor_npc_spawned_and_visible_both_clients',
            bool(pv_rec and pv_c1 and pv_c2),
            dict(server_rec=pv_rec, c1_id=(pv_c1 or {}).get('id'), c2_id=(pv_c2 or {}).get('id')),
        )

        # Stock a cheap Medpac (25 cr) AND an overpriced Vibroblade (150 cr >= live_buy) onto v0001
        _send_chat_and_pump(cluster, c1, '!buy medpac 2')
        _send_chat_and_pump(cluster, c1, '!buy vibro 1')
        _send_chat_and_pump(cluster, c1, '!vendor stock v0001 g_i_medeqpmnt01 25')
        _send_chat_and_pump(cluster, c1, '!vendor stock v0001 g_i_medeqpmnt01 25')
        _send_chat_and_pump(cluster, c1, '!vendor stock v0001 g_w_vbroswrd01 150')

        # Move ShopperKira to Bazaar Vendor NPC, click to open live ModMenuScreen, capture OpenGL shot #2, buy 1x Medpac!
        pv_pos = pv_rec['pos']
        gw_daemon._move_guest('ShopperKira', gw_daemon._safe_point((pv_pos[0] - 1.5, pv_pos[1] - 1.5, pv_pos[2])))
        mmo_h._pump_cluster(cluster, 0.7)
        kira_pre_pv, _ = _live_inventory(gw_daemon, g_kira, 'ShopperKira')
        scr_pv = mmo_h._open_terminal_menu(cluster, c2, int(pv_c2['id']))
        time.sleep(0.35)
        shots['market2_bazaar'] = mmo_h._capture_png(c2, client_defs[1]['dir'], 'market2_bazaar_vendor', SHOT_BAZAAR)
        c2.cmd('guiclick BTN_GAMEPLAY')  # Shopper view Row 0 = first Medpac (25cr)
        mmo_h._pump_cluster(cluster, 0.9)
        _dismiss_menu(cluster, c2)
        kira_post_pv, _ = _live_inventory(gw_daemon, g_kira, 'ShopperKira')
        check(
            'shopper_interacted_and_bought_from_player_vendor_npc',
            scr_pv == 'in_game_menu'
            and shots['market2_bazaar']['bytes'] > 20000
            and max(shots['market2_bazaar']['mean_rgb']) > 5.0
            and kira_post_pv == kira_pre_pv - 25,
            dict(screen=scr_pv, shot=shots['market2_bazaar'], kira_delta=kira_pre_pv - kira_post_pv),
        )

        # 6. Anti-arbitrage NPC buyer buys remaining 25cr Medpac (sold_npc) & skips 150cr Vibroblade!
        gw_daemon.config.vendor_npc_buyer_window_sec = 0
        npc_buys = gw_daemon.vendor_mgr.tick_npc_buyers(gw_daemon, now_ts=time.time() + 10.0)
        v0001_stock_after_npc = gw_daemon.vendor_mgr.browse_vendor_stock('v0001')
        check(
            'npc_buyer_bought_fair_item_and_skipped_overpriced_item',
            len(npc_buys) == 1
            and npc_buys[0]['price'] == 25
            and '(NPC)' in npc_buys[0]['buyer_label']
            and len(v0001_stock_after_npc) == 1
            and v0001_stock_after_npc[0]['resref'] == 'g_w_vbroswrd01',
            dict(npc_buys=npc_buys, remaining=v0001_stock_after_npc),
        )

        # 7. Stall expiry past grace despawns Bazaar NPC cleanly & moves unsold vibroblade + credits to Vault!
        future_ts = time.time() + vendors_mod.BAZAAR_STALL_LEASE_SEC + vendors_mod.STALL_GRACE_SEC + 120.0
        reaped = gw_daemon.vendor_mgr.reap_expired_stalls(gw_daemon, now_ts=future_ts)
        mmo_h._pump_cluster(cluster, 1.0)
        gone_c1 = _wait_vendor_on_client(cluster, c1, pv_rec, want_present=False, timeout=15)
        prec_vex = gw_daemon._ensure_player('MerchantVex', refresh_from_disk=True)
        check(
            'expired_stall_reaped_despawned_and_vault_preserved',
            len(reaped) == 1
            and gone_c1
            and 'v0001' not in gw_daemon.zone_player_vendors
            and int(prec_vex.get('bank_credits') or 0) == 48
            and any(it['resref'] == 'g_w_vbroswrd01' for it in prec_vex.get('bank_items') or ()),
            dict(reaped=reaped, vault_cr=prec_vex.get('bank_credits'), vault_items=prec_vex.get('bank_items')),
        )

        passed_all = all(c['passed'] for c in checks)
        sanitized = {
            'date': datetime.now(timezone.utc).strftime('%Y-%m-%d'),
            'specs': ['MARKET-1', 'MARKET-2'],
            'module': 'manm26aa',
            'passed': passed_all,
            'passed_count': sum(1 for c in checks if c['passed']),
            'total_checks': len(checks),
            'checks': [
                {
                    'name': c['name'],
                    'passed': c['passed'],
                    'summary': re.sub(r'[A-Za-z]:\\[^\s"\']+', '<redacted>', json.dumps(c['detail'], ensure_ascii=False))[:240],
                }
                for c in checks
            ],
            'screenshots': {k: {sk: sv for sk, sv in v.items()} for k, v in shots.items()},
        }
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(json.dumps(sanitized, indent=2) + '\n', encoding='utf-8')
        print(f"ALL_PASSED={passed_all} ({sanitized['passed_count']}/{sanitized['total_checks']})", flush=True)
        return 0 if passed_all else 1
    finally:
        for ch in channels:
            try:
                ch.cmd('quit')
            except Exception:
                pass
            try:
                ch.close()
            except Exception:
                pass
        for p in procs:
            if p.poll() is None:
                try:
                    p.wait(timeout=6)
                except Exception:
                    p.terminate()
        for lf in log_files:
            try:
                lf.close()
            except Exception:
                pass
        if cluster is not None:
            cluster.shutdown()


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
