"""Permanent regression & binary K1/K2 chitin.key + dialog.tlk verification for retail item resrefs and labels."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kotor_player2 import ailive_negotiate as neg_mod  # noqa: E402
from kotor_player2 import dynamic_quests as dq_mod  # noqa: E402
from kotor_player2 import mmo_crafting as craft_mod  # noqa: E402
from kotor_player2 import mmo_economy as econ_mod  # noqa: E402
from kotor_player2 import mmo_ship_fleet as fleet_mod  # noqa: E402
from kotor_player2 import mmo_vendors as vendors_mod  # noqa: E402
from kotor_player2 import sandbox as sandbox_mod  # noqa: E402
from kotor_player2 import sandbox_server as server_mod  # noqa: E402
from kotor_player2 import trade as trade_mod  # noqa: E402

sys.path.insert(0, str(ROOT / 'tests'))
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


def test_retail_item_resrefs_and_labels_invariants_without_game_files():
    # 1. Economy catalogs use true Advanced Medpac (02) and true K2 Padawan Robe (a_robe_02).
    for cat in (econ_mod.K1_CATALOG, econ_mod.K2_CATALOG):
        adv = next(it for it in cat if it.code == 'advmed')
        assert adv.resref == 'g_i_medeqpmnt02' and adv.name == 'Advanced Medpac'
    k2_robe = next(it for it in econ_mod.K2_CATALOG if it.code == 'jedirobe')
    assert k2_robe.resref == 'a_robe_02'

    # 2. Consumable recipes map to true K1/K2 resrefs (zero Antidote Kit / swapped stim / Echani Shield).
    rcp = craft_mod.CONSUMABLE_RECIPES
    assert rcp['alacrity_stim']['k1_resref'] == 'g_i_adrnaline002' and rcp['alacrity_stim']['k2_resref'] == 'g_i_adrnaline002'
    assert rcp['life_support_pack']['k1_resref'] == 'g_i_medeqpmnt03' and rcp['life_support_pack']['k2_resref'] == 'g_i_medeqpmnt03'
    assert rcp['hyper_alacrity']['k1_resref'] == 'g_i_adrnaline005' and rcp['hyper_alacrity']['k2_resref'] == 'g_i_adrnaline005'
    assert rcp['hyper_strength']['k1_resref'] == 'g_i_adrnaline004' and rcp['hyper_strength']['k2_resref'] == 'g_i_adrnaline004'
    assert rcp['verpine_shield']['k1_resref'] == 'g_i_frarmbnds09' and rcp['verpine_shield']['k2_resref'] == 'a_shield_07'

    # 3. trade.KNOWN_K1_ITEMS & _DISCIPLINE_HINT fixes.
    known = trade_mod.KNOWN_K1_ITEMS
    for ghost in ('g_w_plsmgren01', 'g_w_vibrosword01', 'g_w_vbldblswd01', 'g_i_pazcard001', 'g_i_pazcard018'):
        assert ghost not in known
    assert known['g_w_firegren001'] == 'Plasma Grenade'
    assert known['g_w_adhsvgren001'] == 'Adhesive Grenade'
    assert known['g_a_class8005'] == "Calo Nord's Battle Armor"
    assert known['g_w_vbroswrd01'] == 'Vibrosword'
    assert known['g_w_vbrdblswd01'] == 'Vibro Double-Blade'
    assert known['g_i_pazcard_001'] == 'Pazaak Card +1'
    assert known['g_i_pazcard_018'] == 'Pazaak Card +/-6'
    assert any(h in 'g_w_vbrdblswd01' for h in trade_mod._DISCIPLINE_HINT['two_blades'])

    # 4. Dynamic quests, starter Jedi classes, and AI negotiation values never pair Antidote Kit with Advanced Medpac.
    for reward_tbl in (dq_mod.QUEST_REWARD_ITEMS, dq_mod.K2_QUEST_REWARD_ITEMS):
        assert ('g_i_medeqpmnt04', 'Advanced Medpac') not in reward_tbl
        assert ('g_i_medeqpmnt02', 'Advanced Medpac') in reward_tbl
    for cls in sandbox_mod.SANDBOX_CLASSES:
        assert 'a_robe_01' not in cls.armor_candidates
        assert 'g_i_medeqpmnt04' not in cls.kit
    for adv in sandbox_mod.ADVANCED_CLASS_SPECS.values():
        assert 'g_i_medeqpmnt04' not in adv['items']
    assert neg_mod.DEFAULT_ITEM_VALUES['g_i_medeqpmnt02'] > neg_mod.DEFAULT_ITEM_VALUES['g_i_medeqpmnt04']

    # 5. Anti-arbitrage Kolto Crate & medpac bid caps hold across 0.25x..5.0x for all three medpac/antidote resrefs.
    for mult in (0.25, 0.5, 0.75, 1.0, 1.25, 2.0, 5.0):
        crys_bid = max(vendors_mod.max_npc_bid(c, price_multiplier=mult) for c in econ_mod.KOLTO_STARTER_CRYSTALS)
        for med_tpl in ('g_i_medeqpmnt02', 'g_i_medeqpmnt03', 'g_i_medeqpmnt04'):
            bid = vendors_mod.max_npc_bid(med_tpl, price_multiplier=mult)
            assert bid <= 96
            assert crys_bid + bid < 200, (med_tpl, mult, crys_bid, bid)

    with tempfile.TemporaryDirectory() as td:
        mod_root = _make_fake_mod_root(Path(td) / 'mod')
        for mult in (0.25, 1.0, 5.0):
            host = FakeDedicatedHost(module='ebn_m46ab')
            cfg = server_mod.SandboxServerConfig(
                zone_id='ship_leviathan_cmd', port=29110, bot_count=0, vendor_price_multiplier=mult,
            ).clean()
            d = server_mod.SandboxServerDaemon(mod_root, host, Path(td) / f'srv_{mult}', cfg, seed=1)
            d.initialize_world()
            g_capt = dict(id=7, name='Capt', guest=dict(id=200, name='Capt', level=10, credits=5000))
            for _ in range(3):
                fleet_mod.hire_or_promote_crew(d, g_capt, 'Capt', 'medic')
                fleet_mod.upgrade_deck_bay(d, g_capt, 'Capt', 'ship_leviathan_cmd', 'medbay')
            cost, _ = fleet_mod.medpac_requisition_cost(d, 'Capt', 200)
            for med_tpl in ('g_i_medeqpmnt02', 'g_i_medeqpmnt04'):
                sell_sum = econ_mod.sell_value_for(med_tpl, price_multiplier=mult) + econ_mod.sell_value_for('g_w_sbrcrstl01', price_multiplier=mult)
                assert cost > sell_sum, (med_tpl, mult, cost, sell_sum)


def test_retail_binary_chitin_key_and_dialog_tlk_exact_match():
    k1_dir = ROOT / 'test-install'
    k2_dir = ROOT / 'games' / 'k2'
    if not (k1_dir / 'chitin.key').is_file() or not (k2_dir / 'chitin.key').is_file():
        pytest.skip('Retail K1/K2 chitin.key directories unavailable in test environment')

    from pykotor.extract.installation import Installation
    from pykotor.resource.formats.tlk import read_tlk
    from pykotor.resource.generics.uti import read_uti
    from pykotor.resource.type import ResourceType

    k1 = Installation(k1_dir)
    k2 = Installation(k2_dir)
    tlk1 = read_tlk(k1_dir / 'dialog.tlk')
    tlk2 = read_tlk(k2_dir / 'dialog.tlk')
    k1_uti = {r.resname().lower(): r for r in k1.chitin_resources() if r.restype() == ResourceType.UTI}
    k2_uti = {r.resname().lower(): r for r in k2.chitin_resources() if r.restype() == ResourceType.UTI}

    def _tlk_name(pool, tlk, resref: str):
        r = pool.get(resref.lower())
        assert r is not None, f'Missing binary UTI {resref!r}'
        u = read_uti(r.data())
        nm = tlk.get(u.name.stringref).text if u.name.stringref >= 0 else str(u.name)
        return nm.strip(), u

    # 1. Every single entry in trade.KNOWN_K1_ITEMS exists in K1 chitin.key AND matches K1 dialog.tlk verbatim.
    for ref, label in trade_mod.KNOWN_K1_ITEMS.items():
        real_name, _ = _tlk_name(k1_uti, tlk1, ref)
        assert real_name.lower() == label.strip().lower(), f'{ref}: {label!r} != {real_name!r}'

    # 2. K1_CATALOG & K2_CATALOG resrefs exist in their native game AND advmed/jedirobe point to real equippable UTIs.
    for item in econ_mod.K1_CATALOG:
        assert item.resref.lower() in k1_uti
    for item in econ_mod.K2_CATALOG:
        assert item.resref.lower() in k2_uti
    assert 'advanced medpac' in _tlk_name(k1_uti, tlk1, 'g_i_medeqpmnt02')[0].lower()
    assert 'advanced medpac' in _tlk_name(k2_uti, tlk2, 'g_i_medeqpmnt02')[0].lower()
    robe_name, robe_uti = _tlk_name(k2_uti, tlk2, 'a_robe_02')
    assert robe_uti.base_item == 35 and 'padawan robe' in robe_name.lower()

    # 3. Corrected CONSUMABLE_RECIPES match retail K1 & K2 dialog.tlk item names.
    expected_tlk = {
        'alacrity_stim': 'adrenal alacrity',
        'life_support_pack': 'life support pack',
        'hyper_alacrity': 'hyper-adrenal alacrity',
        'hyper_strength': 'hyper-adrenal strength',
        'verpine_shield': 'verpine prototype shield',
    }
    for key, substr in expected_tlk.items():
        spec = craft_mod.CONSUMABLE_RECIPES[key]
        k1_nm, _ = _tlk_name(k1_uti, tlk1, spec['k1_resref'])
        k2_nm, _ = _tlk_name(k2_uti, tlk2, spec['k2_resref'])
        assert substr in k1_nm.lower(), (key, spec['k1_resref'], k1_nm)
        assert substr in k2_nm.lower(), (key, spec['k2_resref'], k2_nm)
