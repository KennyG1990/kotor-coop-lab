"""SandboxServerDaemon: the authoritative world simulator, built from one mixin per concern."""
from __future__ import annotations

from ..mmo_chat_commands import ChatAndInteractionsMixin
from ..mmo_director import WorldDirectorMixin
from ..mmo_progression import ProgressionAndQuestsMixin
from ..mmo_transit import TransitAndHudMixin

from .constants import STARTER_KITS
from .daemon_arrivals import ArrivalsMixin
from .daemon_core import DaemonCoreMixin
from .daemon_menus import RemoteMenusMixin
from .daemon_messages import MessagingMixin
from .daemon_players import PlayerRecordsMixin


class SandboxServerDaemon(
    DaemonCoreMixin,
    RemoteMenusMixin,
    PlayerRecordsMixin,
    MessagingMixin,
    ArrivalsMixin,
    WorldDirectorMixin,
    ProgressionAndQuestsMixin,
    ChatAndInteractionsMixin,
    TransitAndHudMixin,
):
    """Authoritative MMO world simulator driving `--dedicated` real-time sandbox instances."""

    STARTER_KITS = STARTER_KITS
