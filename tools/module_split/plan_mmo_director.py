PLAN = dict(
    module='mmo_director',
    package='world_director',
    package_doc='The world director: clock, spawning, hubs, respawns, world events and live combat, one module per '
                'concern. Import it through mmo_director.',
    cls='WorldDirectorMixin',
    data_module='catalog',
    composite='director',
    keep_imports=True,
    top={
        'barks': ['select_combat_bark_for_template'],
        'loot': ['is_unique_item', 'strip_and_seed_containers'],
        'paths': ['_segment_clear_of_triggers'],
    },
    methods={
        'clock': ('WorldClockMixin', 'The world clock, its phases, and world-wide announcements.', [
            'current_world_hour', 'world_phase_name', 'broadcast_world_clock', 'broadcast_world_event',
            '_compass_bearing',
        ]),
        'npc_barks': ('NpcBarksMixin', 'NPC combat barks and the human phase of bosses.', [
            '_send_npc_bark', '_poll_hostile_combat_barks', '_boss_human_phase',
        ]),
        'spawning': ('SpawningMixin', 'Spawning hostile creatures and tuning their combat AI to the zone.', [
            '_is_force_blueprint', '_is_ranged_blueprint', '_effective_zone_target_level', '_tune_npc_combat_ai',
            '_spawn_hostile_creature',
        ]),
        'hubs': ('HubSetupMixin', 'Hub set-up: clearing story blockers, placing terminals, safe arrival spots.', [
            '_clear_story_blockers', '_spawn_placeable_terminal', '_pick_clear_hub_spot', '_clear_arrival_hostiles',
            '_spawn_hub_terminals', '_cleanup_liv_m99aa_npcs',
        ]),
        'world_init': ('WorldInitMixin', 'initialize_world: building a zone\'s world when the server starts.', [
            'initialize_world',
        ]),
        'respawns': ('RespawnsMixin', 'Camp and patrol respawns, patrol movement, ambient and HQ NPCs.', [
            '_player_near_point', '_respawn_due_camps', '_respawn_due_patrols', '_tick_patrols',
            '_maintain_ambient_and_hq_npcs',
        ]),
        'world_events': ('WorldEventsMixin', 'World bosses, relic rifts and Revan echoes.', [
            '_spawn_world_boss', '_spawn_relic_rift', '_handle_rift_command', '_handle_claim_command', '_tick_relic_rift',
            'grant_revan_echo',
        ]),
        'force_combat': ('ForceCombatMixin', 'NPC damage, boss wards, Force casts, combat feats and Force combos.', [
            '_apply_npc_damage', '_clamp_boss_ward_hp', 'record_force_cast', 'record_combat_feat',
            '_same_alignment_friendly', '_detonate_force_combo', '_has_combat_entities', '_poll_force_combos',
        ]),
        'combat_loop': ('CombatLoopMixin', 'The live combat and spawn loop, and what happens when a mob dies.', [
            '_on_mob_killed', '_update_combat_and_spawns',
        ]),
    },
    mixin_order=['clock', 'npc_barks', 'spawning', 'hubs', 'world_init', 'respawns', 'world_events', 'force_combat',
                 'combat_loop'],
    front_order=['catalog', 'barks', 'loot', 'paths', 'director'],
    docs={
        'catalog': 'World director data: combat bark lines, loot tables and placement constants.',
        'barks': 'Picking an NPC combat bark for a template, its health and tier.',
        'loot': 'Unique items and stripping/seeding containers with loot.',
        'paths': 'Checking a path segment stays clear of area triggers.',
        'director': 'WorldDirectorMixin: the daemon\'s world director, built from one mixin per concern.',
    },
)
PLAN['class'] = PLAN.pop('cls')
