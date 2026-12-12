"""Transfer a single live character without consulting the destination cache."""


class HandoffRefused(RuntimeError):
    """Only fixed, operator-safe reasons belong here."""


def require_connected(source, name, client_id):
    clients = source.host.state('netstatus').get('clients') or ()
    if client_id is None or not any(
        str(c.get('id')) == str(client_id) and (c.get('guest') or {}).get('name') == name
        for c in clients
    ):
        raise HandoffRefused('Traveller no longer connected on the source shard')


def prepare_character(source, destination, name, client_id):
    """Persist and import exactly the named export, never a previous successful snapshot."""
    require_connected(source, name, client_id)
    response = source._sandbox_op('vault_export', name)
    records = response.get('players') or ()
    if response.get('ok') is not True or len(records) != 1 or records[0].get('name') != name:
        raise HandoffRefused('Missing or ambiguous character export')
    token = str(records[0].get('token') or '')
    payload = records[0].get('b64')
    if not token.isdecimal() or not 0 < int(token) < 2**64 or not isinstance(payload, str) or not payload.strip():
        raise HandoffRefused('Incomplete character export')

    player = source._ensure_player(name, mark_dirty=True)
    player.update(owner_token=token, vault_b64=payload)
    source._save_players(names=[name], write_vaults=True)
    reply = destination._sandbox_op('vault_import', name, token, payload)
    if (reply.get('ok') is not True or reply.get('name') != name
            or str(reply.get('token')) != token):
        raise HandoffRefused('Destination did not confirm the exported character')

    # An ordinary arrival profile save can write its cached vault before the next export.
    cached = destination.players.get(name)
    if cached is not None:
        cached.update(owner_token=token, vault_b64=payload)
