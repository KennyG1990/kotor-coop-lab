"""CraftingManager: the crafting state for one server, built from one mixin per concern."""
from __future__ import annotations

from .mgr_harvesters import HarvestersMixin
from .mgr_implants import ImplantInstallMixin
from .mgr_keyed_gear import KeyedGearMixin
from .mgr_materials import MaterialsMixin
from .mgr_parts import PartsMixin
from .mgr_reforge import ReforgeMixin
from .mgr_repair import RepairMixin
from .mgr_specializations import SpecializationsMixin
from .mgr_store import CraftingStoreMixin
from .mgr_synthesis import SynthesisMixin
from .mgr_work_orders import WorkOrdersMixin


class CraftingManager(
    CraftingStoreMixin,
    SpecializationsMixin,
    MaterialsMixin,
    PartsMixin,
    RepairMixin,
    SynthesisMixin,
    WorkOrdersMixin,
    HarvestersMixin,
    KeyedGearMixin,
    ReforgeMixin,
    ImplantInstallMixin,
):
    """Thread/cluster-safe persistent state for planetary materials, sub-components, schematics, & crafted gear."""
