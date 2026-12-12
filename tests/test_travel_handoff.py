"""STAB-1. Exercise the ship and the actual coordinator without starting game processes."""
from unittest.mock import Mock

import pytest

from kotor_player2.sandbox_cluster import SandboxClusterCoordinator
from kotor_player2.sandbox_server import SandboxServerConfig
from test_sandbox_server import FakeDedicatedHost, _make_fake_mod_root


@pytest.fixture
def route(tmp_path):
    root = _make_fake_mod_root(tmp_path / 'mod')
    modules = root / 'test-install' / 'modules'
    modules.mkdir(parents=True, exist_ok=True)
    for zone in ('danm13', 'ebo_m12aa', 'korr_m33aa'):
        (modules / (zone + '.rim')).write_bytes(b'RIM ')

    def spawn(cfg, folder):
        host = FakeDedicatedHost(module=cfg.zone_id)
        host.clients = []
        return dict(host=host, proc=None, log_handle=None, runtime_dir=folder, control_port=0)

    cfg = SandboxServerConfig(zone_id='danm13', bot_count=0, authoritative_vault=True).clean()
    cluster = SandboxClusterCoordinator(root, tmp_path / 'cluster', cfg, shard_spawner=spawn)
    try:
        src = cluster.ensure_shard('danm13')['daemon']
        ship = cluster.ensure_shard('ebo_m12aa')['daemon']
        guest = dict(id=7, name='Aria', guest=dict(id=200, name='Aria', level=3))
        src.host.clients = [guest]
        yield cluster, src, ship, guest
    finally:
        cluster._udp_mux = None
        cluster.shutdown()


@pytest.mark.parametrize('fault', ['refused', 'exception', 'wrong_name', 'wrong_token', 'empty',
                                   'stale', 'missing_token', 'disconnected', 'save', 'phase', 'redirect'])
def test_board_only_after_acceptance(route, monkeypatch, fault):
    cluster, src, ship, guest = route
    original = ship._sandbox_op
    src._ensure_player('Aria')['vault_b64'] = 'OLD'
    src._ensure_player('Aria')['owner_token'] = '1234'
    src._ensure_player('Aria')['active_faction_quest'] = {'is_hidden': True}
    src._save_players(names=['Aria'], write_vaults=True)
    mux = Mock(packets_dropped=0, packets_forwarded=0, transfer_matches=0, transfer_mismatches=0)
    mux.is_ip_transfer_inflight.return_value = False
    mux.resolve_client_addr.return_value = ('127.0.0.1', 50123)
    mux.reserve_transfer.return_value = 'reserved'
    cluster._udp_mux = mux

    def destination(op, *args):
        if op == 'phase' and fault == 'phase':
            return dict(ok=True, player='Other', phase_id=args[-1])
        if op == 'vault_import':
            if fault == 'exception':
                raise RuntimeError('simulated refusal')
            if fault == 'refused':
                return {'ok': False}
            if fault == 'empty':
                return {'ok': True}
            if fault == 'wrong_name':
                return dict(ok=True, name='Other', token=args[1])
            if fault == 'wrong_token':
                return dict(ok=True, name=args[0], token='999')
        return original(op, *args)

    with monkeypatch.context() as scoped:
        scoped.setattr(ship, '_sandbox_op', destination)
        if fault == 'redirect':
            command = src._sandbox_op
            def refuse_redirect(op, *args):
                if op == 'redirect':
                    return {'ok': False}
                return command(op, *args)
            scoped.setattr(src, '_sandbox_op', refuse_redirect)
        if fault == 'disconnected':
            src.host.clients.clear()
        if fault in ('stale', 'missing_token'):
            original_src = src._sandbox_op
            def export(op, *args):
                if op == 'vault_export':
                    return dict(ok=True, players=[dict(name='Aria' if fault == 'missing_token' else 'Other',
                                                       token='0' if fault == 'missing_token' else '777', b64='AAAA')])
                return original_src(op, *args)
            scoped.setattr(src, '_sandbox_op', export)
        if fault == 'save':
            save = src._save_players
            def failed_save(*args, **kwargs):
                if kwargs.get('write_vaults'):
                    raise OSError('simulated storage fault')
                return save(*args, **kwargs)
            scoped.setattr(src, '_save_players', failed_save)
        assert not src._board_ship('Aria', guest, clients=[guest])
    assert not src.host.redirects
    assert src.players['Aria']['active_faction_quest'] == {'is_hidden': True}
    assert 'aria' not in cluster._expected_shard_for_player
    assert 'aria' not in cluster._expected_shard_expiry
    assert mux.cancel_transfer.call_count == mux.reserve_transfer.call_count
    cluster._udp_mux = None
    src.host.clients = [guest]
    assert src._board_ship('Aria', guest, clients=[guest])
    assert len(src.host.redirects) == 1
    assert ship.host.vault_store['Aria'] == src.host.vault_store['Aria']


def test_ramp_rejection_after_course_selection_and_retry(route, monkeypatch):
    cluster, src, ship, guest = route
    assert src._board_ship('Aria', guest, clients=[guest])
    ship.host.clients = [guest]
    dest = cluster.ensure_shard('korr_m33aa')['daemon']
    assert ship._chart_ebon_hawk_course('Aria', 'korr_m33aa', clients=[guest])
    assert not ship.host.redirects
    with monkeypatch.context() as scoped:
        ship._ensure_player('Aria')['visiting_ship_owner'] = 'Captain'
        ship._save_players(names=['Aria'])
        scoped.setattr(ship, '_can_visit_ship', lambda *_: (True, ''))
        scoped.setattr(dest, '_sandbox_op', Mock(return_value={'ok': False}))
        assert not ship._disembark_ebon_hawk_crew('Aria', guest, 'korr_m33aa', [guest])
        assert ship.host.clients == [guest]
        assert not ship.host.redirects
        assert ship._ensure_player('Aria', refresh_from_disk=True)['visiting_ship_owner'] == 'Captain'
    assert ship._disembark_ebon_hawk_crew('Aria', guest, 'korr_m33aa', [guest])
    assert len(ship.host.redirects) == 1
    assert dest.host.vault_store['Aria'] == ship.host.vault_store['Aria']


def test_deferred_refusal_does_not_redirect_reused_client_id(route):
    cluster, src, ship, guest = route
    cluster._pending_transfers.append(dict(kind='ready', source_daemon=src, guest_entry=guest,
                                           gname='Aria', dest_key='ebo_m12aa'))
    src.host.clients = [dict(id=7, name='Other', guest=dict(id=402, name='Other'))]
    cluster._poll_pending_transfers()
    assert not src.host.redirects
    assert not cluster._pending_transfers
    assert not cluster._expected_shard_for_player
    assert cluster.recent_errors[-2]['source'] == 'character_handoff'


def test_client_owned_travel_still_uses_optional_import(route, monkeypatch):
    cluster, src, ship, guest = route
    cluster.config.authoritative_vault = False
    seed = Mock(return_value=False)
    monkeypatch.setattr(ship, 'import_player_vault', seed)
    assert src._board_ship('Aria', guest, clients=[guest])
    seed.assert_called_once_with('Aria')
    assert len(src.host.redirects) == 1


def test_ready_shard_cannot_replace_fresh_character_on_profile_save(route):
    cluster, src, ship, guest = route
    ship._ensure_player('Aria').update(owner_token='1', vault_b64='OLD')
    assert src._board_ship('Aria', guest, clients=[guest])
    snap = src.host.vault_store['Aria']
    ship._ensure_player('Aria', refresh_from_disk=True, mark_dirty=True)
    ship._save_players(names=['Aria'])
    assert ship.cluster_store.load_player_vault('Aria') == (snap['token'], snap['b64'])


def test_reconnect_does_not_inherit_delayed_transfer(route):
    cluster, src, ship, guest = route
    cluster._pending_transfers.append(dict(kind='ready', source_daemon=src, guest_entry=guest,
                                           gname='Aria', dest_key='ebo_m12aa'))
    src.host.clients = [dict(guest, id=18)]
    cluster.shards['danm13']['last_clients'] = src.host.clients
    cluster._poll_pending_transfers()
    assert not src.host.redirects
    assert not cluster._expected_shard_for_player


def test_cleanup_error_after_redirect_keeps_routing(route, monkeypatch):
    cluster, src, ship, guest = route
    with monkeypatch.context() as scoped:
        scoped.setattr(src, '_evict_player', Mock(side_effect=RuntimeError('failed cleanup')))
        assert src._board_ship('Aria', guest, clients=[guest])
    assert len(src.host.redirects) == 1
    assert cluster._expected_shard_for_player['aria'] == 'ebo_m12aa'
    assert 'redirect cleanup' in src.last_give_error
