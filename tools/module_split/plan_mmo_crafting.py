PLAN = dict(
    module='mmo_crafting',
    package='crafting',
    package_doc='Crafting, harvesting and gear systems, one module per concern. Import them through mmo_crafting.',
    cls='CraftingManager',
    data_module='catalog',
    composite='manager',
    top={
        'rules_quality': [
            'harvester_deed_cost_for', 'harvester_fuel_cost_for', 'current_epoch_index', '_det_rng', 'roll_planet_survey',
            'galaxy_survey_snapshot', 'weighted_quality', '_quantized_bucket', 'repair_cost_for', 're_scrap_credit_cap',
            'build_turn_condition', 'derive_quality_tier', '_player_crafting_skills',
        ],
        'rules_attunement': [
            'gear_attune_enabled', 'gear_attune_slots', 'gear_attune_cost', 'item_requires_gear_attune',
            'is_item_effectively_attenuated', 'gear_attune_companion_check',
        ],
        'rules_crystals': [
            'derive_crystal_grade', '_format_graded_saber_with_grade', 'format_graded_saber_name', 'essence_properties',
            'check_essence_fit_cap',
        ],
        'rules_cosmetics': [
            'list_cosmetic_variants', 'resolve_cosmetic_variant', 'validate_cosmetic_pair', 'reforge_cost_for',
            '_canonical_set_planet', '_infer_frame_key_from_ledger', 'evaluate_crafted_set_bonuses',
        ],
        'rules_implants': [
            '_is_gear2_ion_side_effect', 'list_available_augment_modules', 'implant_module_cap', 'implant_install_dc',
            'build_implant_properties',
        ],
        'rules_gadgets': [
            'list_phase1_gadgets', 'gadget_tech_point_pool', 'gadget_save_dc', 'gadget_tier_from_quality',
            'gadget_power_level', 'gadget_point_cost', 'gadget_scale_summary', 'validate_activate_gadget_prop',
            'validate_gadget_props',
        ],
        'rules_forging': ['validate_on_hit_rider', 'derive_forged_properties', '_step_session_action'],
        'world': ['_craft_mgr', 'sync_zone_crafting_objects', 'sync_zone_harvesters', 'apply_death_wear'],
        'menus': [
            'open_harvester_menu', 'open_synthesis_screen', 'open_specializations_menu', 'open_work_orders_menu',
            'open_biochem_menu', 'open_cosmetic_select_menu', 'open_implant_workbench_menu', 'open_gadget_select_menu',
            'open_frame_picker_menu', 'open_reforge_menu', 'open_forge_submenu', 'open_gear_attune_menu',
            'open_workbench_menu',
        ],
        'commands': [
            'handle_harvester_command', 'handle_node_harvest', 'handle_survey_command', 'handle_craft_command',
            'handle_re_command', 'handle_repair_command',
        ],
    },
    methods={
        'mgr_store': ('CraftingStoreMixin', 'The crafting state file: loading, atomic saves, crafter records and id counters.', [
            '__init__', '_crafting_path', '_empty_state', '_atomic_write_json', '_load_unlocked', '_load', '_save_unlocked',
            '_empty_crafter', '_ensure_crafter_unlocked', '_alloc_sub_id_unlocked', '_alloc_craft_id_unlocked',
            '_alloc_order_id_unlocked', '_alloc_harvester_id_unlocked',
        ]),
        'mgr_specializations': ('SpecializationsMixin', 'Crafting specializations: learning, dropping and matching them.', [
            'has_specialization_for_frame', 'has_specialization_for_part', '_matching_specs_for_frame',
            'get_specializations', 'learn_specialization', 'drop_specialization',
        ]),
        'mgr_materials': ('MaterialsMixin', 'Material lots, salvage cores, catalysts, essences and schematic scrolls.', [
            'add_material_lot', 'grant_salvage_core', 'salvage_balance', 'grant_catalyst', 'grant_essence',
            '_normalize_schematic_scroll_id', 'grant_schematic_scroll', 'take_schematic_scroll', 'learn_schematic_scroll',
            'salvage_schematic_scroll',
        ]),
        'mgr_parts': ('PartsMixin', 'Transponder keys and subcomponents.', [
            'craft_transponder_key', 'craft_subcomponent', 'transfer_subcomponent',
        ]),
        'mgr_repair': ('RepairMixin', 'Repair kits, repairing crafted items and reverse engineering.', [
            'buy_repair_kit', 'repair_crafted_item', 'reverse_engineer_item',
        ]),
        'mgr_synthesis': ('SynthesisMixin', 'Synthesis sessions at the workbench, from start to the finished forged item.', [
            'start_synthesis_session', 'prune_stale_sessions', 'abort_synthesis_session', 'advance_synthesis_session',
            '_handle_failed_synthesis', '_deliver_forge_spec', '_finalize_forged_item',
        ]),
        'mgr_work_orders': ('WorkOrdersMixin', 'CRAFT-5: raid catalyst work orders and bio-chem consumables.', [
            'prune_terminal_records_unlocked', '_reap_expired_work_orders_unlocked', 'post_work_order', 'cancel_work_order',
            'list_work_orders', 'claim_work_order', 'collect_work_order_rewards', 'craft_consumable',
        ]),
        'mgr_harvesters': ('HarvestersMixin', 'CRAFT-7: deployable planetary extraction harvesters.', [
            '_merge_lot_list_unlocked', 'list_harvesters', 'buy_harvester_deed', '_is_frontier_harvester_zone',
            'deploy_harvester', 'fuel_harvester', '_despawn_harvester_object', 'step_harvesters', 'collect_harvester',
            'pack_harvester',
        ]),
        'mgr_keyed_gear': ('KeyedGearMixin', 'GEAR-3: keyed gear slot budgets and short-rest keying.', [
            '_live_craft_ids_for_player', '_owned_keyable_ledger_items_unlocked', '_ledger_attune_cost',
            'player_gear_attune_summary', 'queue_gear_attune', 'complete_short_rest_attunement', 'unattune_gear',
            'clear_item_attunement', 'enforce_level_cap_after_respec',
        ]),
        'mgr_reforge': ('ReforgeMixin', 'CRAFT-6: socket reforging, the corruption purifier and set synergies.', [
            'evaluate_player_set_bonuses', '_find_ledger_entry_unlocked', '_strip_old_essence_props',
            '_cleanse_corrupted_props_fallback', 'reforge_crafted_item',
        ]),
        'mgr_implants': ('ImplantInstallMixin', 'GEAR-2: installing cybernetic implants at the workbench (Treat Injury).', [
            'attempt_implant_install',
        ]),
    },
    # deploy_harvester calls sync_zone_harvesters, which needs the finished manager: look it up when called.
    deferred={'mgr_harvesters': {'sync_zone_harvesters': 'world'}},
    mixin_order=['mgr_store', 'mgr_specializations', 'mgr_materials', 'mgr_parts', 'mgr_repair', 'mgr_synthesis',
                 'mgr_work_orders', 'mgr_harvesters', 'mgr_keyed_gear', 'mgr_reforge', 'mgr_implants'],
    front_order=['catalog', 'rules_quality', 'rules_attunement', 'rules_crystals', 'rules_cosmetics', 'rules_implants',
                 'rules_gadgets', 'rules_forging', 'manager', 'world', 'menus', 'commands'],
    docs={
        'catalog': 'Crafting constants and data tables: recipes, frames, gadgets, essences, cosmetics, harvester numbers.',
        'rules_quality': 'Planet surveys, quality rolls, repair and salvage costs, harvester prices.',
        'rules_attunement': 'Gear attunement (keyed gear) rules.',
        'rules_crystals': 'Lightsaber crystal grades, essences and graded saber names.',
        'rules_cosmetics': 'Cosmetic variants, reforge costs and crafted set bonuses.',
        'rules_implants': 'Cybernetic implant rules: module caps, install DCs and properties.',
        'rules_gadgets': 'Wrist gadget rules: tech points, save DCs, power levels and prop checks.',
        'rules_forging': 'Forged item properties and synthesis session steps.',
        'manager': 'CraftingManager: the crafting state for one server, built from one mixin per concern.',
        'world': 'Keeping workbenches, veins and harvesters in the live zones in step with crafting state.',
        'menus': 'The Comlink (ModMenuScreen) crafting screens.',
        'commands': 'Player crafting actions (harvest, survey, craft, reverse engineer, repair).',
    },
)
PLAN['class'] = PLAN.pop('cls')
