"""ChatAndInteractionsMixin: the daemon's chat and world interactions, built from one mixin per concern."""
from __future__ import annotations
from .dispatch import ChatDispatchMixin
from .interactions import InteractionsMixin
from .party_pvp import PartyAndPvpMixin
from .services import ServicesMixin
from .trade_guild import TradeAndGuildMixin


class ChatAndInteractionsMixin(
    ChatDispatchMixin,
    PartyAndPvpMixin,
    TradeAndGuildMixin,
    ServicesMixin,
    InteractionsMixin,
):
    """Chat commands (`!party`, `!guild`, `!trade`, `!pvp`, etc.), terminal clicks, and Kolto/chests."""
