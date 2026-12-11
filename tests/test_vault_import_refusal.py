"""#275: a world that refuses a travelling character's saved record tells admins why, and never players."""
from types import SimpleNamespace

from kotor_player2.mmo_server.daemon_players import PlayerRecordsMixin


class _Daemon(PlayerRecordsMixin):
    def __init__(self, refuse: str = ''):
        self.zone = SimpleNamespace(zone_id='401dxn')
        self.cluster_store = None
        self.admin_lines = []
        self.said = []
        self.ops = []
        self._refuse = refuse
        self._rec = {'owner_token': '1234', 'vault_b64': 'AAAA'}

    def _ensure_player(self, name, refresh_from_disk=False):
        return self._rec

    def _sandbox_op(self, *args):
        self.ops.append(args)
        if self._refuse:
            raise RuntimeError(f'Game refused coopsandbox: Command failed: coopsandbox vault_import: {self._refuse}')
        return {'ok': True}

    def _log_admin(self, text):
        self.admin_lines.append(text)

    def _say(self, text):
        self.said.append(text)


def test_a_refused_import_tells_admins_why():
    d = _Daemon(refuse='unknown power 300')
    assert d.import_player_vault('Hunt') is False
    assert d.ops and d.ops[0][0] == 'vault_import'
    assert d.admin_lines == ["[VAULT] 401dxn refused Hunt's saved character (unknown power 300); "
                             'they arrive with a fresh one.']
    assert d.said == []


def test_an_accepted_import_logs_nothing():
    d = _Daemon()
    assert d.import_player_vault('Hunt') is True
    assert d.admin_lines == []


def test_no_saved_record_is_not_a_refusal():
    d = _Daemon(refuse='unknown power 300')
    d._rec = {}
    assert d.import_player_vault('Hunt') is False
    assert d.ops == [] and d.admin_lines == []
