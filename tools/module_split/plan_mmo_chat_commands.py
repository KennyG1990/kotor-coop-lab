PLAN = dict(
    module='mmo_chat_commands',
    package='mmo_chat',
    package_doc='Chat, parties, PvP, trade and world interactions for the daemon, one module per concern. '
                'Import them through mmo_chat_commands.',
    cls='ChatAndInteractionsMixin',
    data_module='constants',
    composite='chat_and_interactions',
    keep_imports=True,
    top={},
    methods={
        'dispatch': ('ChatDispatchMixin', 'Reading chat lines and menu picks, and the command gate (admin-only commands, '
                     'world hints for players).', [
            '_diegetic_redirect_hint', '_is_admin_player', '_process_chat_and_clicks',
        ]),
        'party_pvp': ('PartyAndPvpMixin', 'Parties, rallies, alignment, PvP flags, sanctuaries and damage records.', [
            '_alignment_band', '_pvp_order_for_faction_id', '_pvp_order_of', '_is_beacon_contestant',
            '_set_beacon_contestant', '_is_pvp_pair_hostile', '_party_of', '_zone_is_safe', '_is_in_sanctuary',
            '_sync_guest_party_and_pvp', '_leave_party_by_name', '_record_guest_damage', '_handle_party_command',
            '_handle_rally_command', '_handle_align_command', '_handle_pvp_command', '_handle_peace_command',
        ]),
        'trade_guild': ('TradeAndGuildMixin', 'Player-to-player trade and guilds.', [
            '_handle_trade_command', '_handle_guild_command',
        ]),
        'services': ('ServicesMixin', 'The combat holodeck, conquest reports and kolto crystals.', [
            '_handle_holodeck_command', '_handle_conquest_command', '_buy_kolto_crystal',
        ]),
        'interactions': ('InteractionsMixin', 'Clicks on NPCs, terminals, chests and quest targets in the world.', [
            '_poll_interactions', '_same_dq_party', '_resolve_dq_click_target', '_claim_nearby_chest',
        ]),
    },
    mixin_order=['dispatch', 'party_pvp', 'trade_guild', 'services', 'interactions'],
    front_order=['chat_and_interactions'],
    docs={
        'constants': 'Chat and interaction constants.',
        'chat_and_interactions': 'ChatAndInteractionsMixin: the daemon\'s chat and world interactions, built from one '
                                 'mixin per concern.',
    },
)
PLAN['class'] = PLAN.pop('cls')
