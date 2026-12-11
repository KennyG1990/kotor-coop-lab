PLAN = dict(
    module='sandbox_server',
    package='mmo_server',
    package_doc='The dedicated MMO server: config, the AI router and the world daemon, one module per concern. '
                'Import them through sandbox_server.',
    cls='SandboxServerDaemon',
    data_module='constants',
    data_to={'SERVER_PRESETS': 'config'},
    composite='daemon',
    keep_imports=True,
    top={
        'menu_actions': ['_BoundMenuActions'],
        'config': ['_clean_int', '_clean_float', '_clean_bool', 'SandboxServerConfig', 'apply_server_preset',
                   'server_config_path', 'save_server_config', 'load_server_config'],
        'ai_router': ['_project_game_client_id', '_resolve_openrouter_key', 'SandboxAiRouter', 'ping_ai_backend'],
    },
    methods={
        'daemon_core': ('DaemonCoreMixin', 'Daemon start-up, engine ops, the per-tick step, shutdown and the status file.', [
            '__init__', '_sandbox_op', '_safe_point', '_despawn_personal_champion', '_prune_runtime_state',
            'consume_relay_messages', 'step', 'shutdown', '_handle_destiny_spend_event', 'write_status',
        ]),
        'daemon_menus': ('RemoteMenusMixin', 'Menus sent to players\' screens, their expiry, and redirecting guests.', [
            '_invoke_menu_dismiss', '_clear_pending_menus_for', '_prune_expired_menus', '_latest_clients',
            'send_remote_menu', 'redirect_guest',
        ]),
        'daemon_players': ('PlayerRecordsMixin', 'Player records: loading, saving, vault snapshots and eviction.', [
            '_evict_player', 'sync_vault_snapshots', 'import_player_vault', '_players_path', '_players_backup_path',
            '_read_json_dict', '_call_store', '_load_players', '_save_players', '_ensure_player',
        ]),
        'daemon_messages': ('MessagingMixin', 'Messages to chat: world, combat, ship, one player, private.', [
            '_say', '_say_combat', '_say_to_ship', '_say_to_player', '_say_private',
        ]),
        'daemon_arrivals': ('ArrivalsMixin', 'New arrivals: class key, epoch, starter kits and first provisioning.', [
            '_guest_class_key', '_current_epoch_tag', '_grant_starter_kit', '_provision_new_guests',
        ]),
    },
    mixin_order=['daemon_core', 'daemon_menus', 'daemon_players', 'daemon_messages', 'daemon_arrivals'],
    front_order=['constants', 'menu_actions', 'config', 'ai_router', 'daemon'],
    docs={
        'constants': 'Server constants: name patterns, starter kits and feats, class ids, districts, player caps.',
        'menu_actions': 'The list of menu actions bound to a menu sent to a player.',
        'config': 'SandboxServerConfig, its presets, and loading and saving the server config file.',
        'ai_router': 'SandboxAiRouter: the server\'s model calls (Player2 or OpenRouter) for NPCs, councils and quests.',
        'daemon': 'SandboxServerDaemon: the authoritative world simulator, built from one mixin per concern.',
    },
)
PLAN['class'] = PLAN.pop('cls')
