"""Unit tests for per-epoch starter kits, arrival safety bubble, and non-overlapping hub spawns."""
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import sandbox as sandbox_mod  # noqa: E402
from kotor_player2 import sandbox_server  # noqa: E402


class _FakeHost:
    def __init__(self, ops_log=None):
        self.ops = ops_log if ops_log is not None else []
        self.cmds = []

    def cmd(self, text):
        self.cmds.append(text)
        return {'ok': True, 'output': []}

    def state(self, text):
        self.cmds.append(text)
        return {'ok': True}

    def sandbox_op(self, *args):
        self.ops.append(args)
        return {'ok': True}


def test_per_epoch_starter_kits_grant_k2_gear_after_k1_transfer(tmp_path):
    host = _FakeHost()
    state_dir = tmp_path / 'state'
    state_dir.mkdir(parents=True)
    cfg = sandbox_server.SandboxServerConfig(galaxy_mode='combined', zone_id='tar_m02aa').clean()
    d_k1 = sandbox_server.SandboxServerDaemon(
        tmp_path, host, state_dir, cfg,
        seed=7,
    )
    granted_cmds = []
    d_k1._sandbox_op = lambda *a: (granted_cmds.append(a), {'ok': True, 'items': a[4].split(',') if a[0] == 'grant' else []})[1]

    guest = {'id': 1, 'name': 'ExileFerry', 'guest': {'name': 'ExileFerry', 'class': 'soldier'}}
    n1 = d_k1._grant_starter_kit(guest, 'soldier', announce=True)
    assert n1 == len(sandbox_server.STARTER_KITS['soldier'])
    prec = d_k1._ensure_player('ExileFerry')
    assert 'k1:soldier' in prec['granted_kits']

    # Now switch to K2 Nar Shaddaa daemon sharing the same player vault directory
    cfg_k2 = sandbox_server.SandboxServerConfig(galaxy_mode='combined', zone_id='301nar').clean()
    d_k2 = sandbox_server.SandboxServerDaemon(
        tmp_path, host, state_dir, cfg_k2,
        seed=7,
    )
    k2_grants = []
    d_k2._sandbox_op = lambda *a: (k2_grants.append(a), {'ok': True, 'items': a[4].split(',') if a[0] == 'grant' else []})[1]

    d_k2._provision_new_guests([{'id': 1, 'name': 'ExileFerry', 'guest': {'id': 9001, 'name': 'ExileFerry', 'class': 'soldier'}}])
    grant_calls = [c for c in k2_grants if c[0] == 'grant']
    assert len(grant_calls) == 1
    assert 'a_light_01' in grant_calls[0][4]
    prec2 = d_k2._ensure_player('ExileFerry', refresh_from_disk=True)
    assert 'k2:soldier' in prec2['granted_kits']


def test_arrival_safety_bubble_and_non_overlapping_hub_spots(tmp_path):
    host = _FakeHost()
    state_dir = tmp_path / 'state2'
    state_dir.mkdir(parents=True)
    cfg = sandbox_server.SandboxServerConfig(galaxy_mode='combined', zone_id='401dxn').clean()
    daemon = sandbox_server.SandboxServerDaemon(
        tmp_path, host, state_dir, cfg,
        seed=7,
    )
    daemon.leader_id = 10
    daemon.player_id = 11
    moves = []
    daemon._sandbox_op = lambda *a: (moves.append(a), {'ok': True})[1]

    base = (-117.25, -143.81, 42.88)
    nearby = [
        {'id': 10, 'type': 'creature', 'pos': list(base), 'hostile': False},
        {'id': 201, 'type': 'creature', 'pos': [-115.0, -142.0, 42.88], 'hostile': True, 'dead': False},
        {'id': 202, 'type': 'creature', 'pos': [-60.0, -110.0, 42.88], 'hostile': True, 'dead': False},
    ]
    walkable = [(-114.0, -141.0, 42.88), (-113.5, -144.5, 42.88), (-75.0, -120.0, 42.88)]
    relocated = daemon._clear_arrival_hostiles(base, nearby, walkable, min_clearance=18.0)
    assert relocated == [201]
    assert len(moves) == 1 and moves[0][0] == 'move' and moves[0][1] == '201'
    dst_dist = math.hypot(float(moves[0][2]) - base[0], float(moves[0][3]) - base[1])
    assert dst_dist >= 28.0

    occupied = [base]
    spots = [
        daemon._pick_clear_hub_spot(base, walkable, occupied, min_base=2.5, max_base=11.0, min_sep=2.2)
        for _ in range(5)
    ]
    for i, s1 in enumerate(spots):
        assert math.hypot(s1[0] - base[0], s1[1] - base[1]) >= 2.2
        for s2 in spots[i + 1:]:
            assert math.hypot(s1[0] - s2[0], s1[1] - s2[1]) >= 2.19


def test_clear_arrival_hostiles_handles_predators_and_snapback_removal(tmp_path):
    host = _FakeHost()
    state_dir = tmp_path / 'state_pred'
    state_dir.mkdir(parents=True)
    cfg = sandbox_server.SandboxServerConfig(galaxy_mode='combined', zone_id='401dxn').clean()
    daemon = sandbox_server.SandboxServerDaemon(tmp_path, host, state_dir, cfg, seed=7)
    daemon.leader_id = 10
    daemon.player_id = 11
    base = (-117.25, -143.81, 42.88)

    ops = []

    def _mock_op(*args):
        ops.append(args)
        if args[0] == 'move':
            # Simulate walkmesh snapping the Cannok right back into the arrival bubble
            return {'ok': True, 'x': base[0] + 2.0, 'y': base[1] + 1.0, 'z': base[2]}
        return {'ok': True}

    daemon._sandbox_op = _mock_op
    nearby = [
        {'id': 301, 'type': 'creature', 'name': 'Cannok', 'tag': 'c_cannok01',
         'pos': [-115.0, -142.0, 42.88], 'hostile': False, 'faction': 6, 'dead': False},
    ]
    relocated = daemon._clear_arrival_hostiles(base, nearby, [], min_clearance=18.0)
    assert relocated == [301]
    assert ops[0][0] == 'move' and ops[0][1] == '301'
    assert ops[1] == ('remove_object', 301)


def test_spawn_hostile_creature_rejects_mobs_snapping_near_hub_plaza(tmp_path):
    host = _FakeHost()
    state_dir = tmp_path / 'state_spawn'
    state_dir.mkdir(parents=True)
    cfg = sandbox_server.SandboxServerConfig(galaxy_mode='combined', zone_id='401dxn').clean()
    daemon = sandbox_server.SandboxServerDaemon(tmp_path, host, state_dir, cfg, seed=7)
    base = (-117.25, -143.81, 42.88)
    daemon.districts['hub_plaza'] = base

    ops = []

    def _mock_op(*args):
        ops.append(args)
        if args[0] == 'spawn':
            return {'ok': True, 'id': 405, 'maxhp': 90, 'x': base[0] + 3.0, 'y': base[1] - 2.0, 'z': base[2]}
        return {'ok': True}

    daemon._sandbox_op = _mock_op
    res = daemon._spawn_hostile_creature(('c_cannok01',), (-80.0, -110.0, 42.88))
    assert res is None
    assert ops == [
        ('spawn', 'c_cannok01', '-80.00', '-110.00', '42.88', 1, 0),
        ('remove_object', 405),
    ]

