"""The crafting state file: loading, atomic saves, crafter records and id counters."""
from __future__ import annotations

from pathlib import Path
import json
import os
import threading
from .. import cluster_store as store_mod


class CraftingStoreMixin:
    """The crafting state file: loading, atomic saves, crafter records and id counters."""

    def __init__(self, server_dir, *, server_seed: int = 42, lock=None, cluster_store=None):
        self.server_dir = Path(server_dir)
        self.server_seed = int(server_seed)
        self.lock = lock if lock is not None else threading.RLock()
        self.cluster_store = (
            cluster_store
            if cluster_store is not None
            else store_mod.ClusterStore(self.server_dir, lock=self.lock, keep_open=False)
        )
        self.data: dict = {}
        self.sessions: dict[str, dict] = {}
        self._load()

    def _crafting_path(self) -> Path:
        return self.server_dir / 'crafting.json'

    @staticmethod
    def _empty_state(seed: int) -> dict:
        return {
            'version': 1,
            'server_seed': int(seed),
            'next_sub_id': 1,
            'next_craft_id': 1,
            'next_order_id': 1,
            'next_harvester_id': 1,
            'players': {},
            'crafted_ledger': {},
            'work_orders': [],
            'pending_deliveries': {},
            'pending_payouts': {},
            'harvesters': [],
            'harvester_vault': {},
        }

    @staticmethod
    def _atomic_write_json(path: Path, payload: dict) -> None:
        tmp = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            nonce = f'{os.getpid()}.{threading.get_ident()}'
            tmp = path.with_name(f'{path.name}.{nonce}.tmp')
            with tmp.open('w', encoding='utf-8') as f:
                f.write(json.dumps(payload, indent=2))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            tmp = None
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def _load_unlocked(self) -> dict:
        state = self._empty_state(self.server_seed)
        raw = (
            self.cluster_store.load_crafting_unlocked()
            if (self.cluster_store.lock is self.lock)
            else self.cluster_store.load_crafting()
        )
        if isinstance(raw, dict):
            if isinstance(raw.get('players'), dict):
                state['players'] = raw['players']
            if isinstance(raw.get('crafted_ledger'), dict):
                state['crafted_ledger'] = raw['crafted_ledger']
            if isinstance(raw.get('work_orders'), list):
                state['work_orders'] = raw['work_orders']
            if isinstance(raw.get('pending_deliveries'), dict):
                state['pending_deliveries'] = raw['pending_deliveries']
            if isinstance(raw.get('pending_payouts'), dict):
                state['pending_payouts'] = raw['pending_payouts']
            if isinstance(raw.get('harvesters'), list):
                state['harvesters'] = raw['harvesters']
            if isinstance(raw.get('harvester_vault'), dict):
                state['harvester_vault'] = raw['harvester_vault']
            try:
                state['next_sub_id'] = max(1, int(raw.get('next_sub_id') or 1))
            except (TypeError, ValueError):
                pass
            try:
                state['next_craft_id'] = max(1, int(raw.get('next_craft_id') or 1))
            except (TypeError, ValueError):
                pass
            try:
                state['next_order_id'] = max(1, int(raw.get('next_order_id') or 1))
            except (TypeError, ValueError):
                pass
            try:
                state['next_harvester_id'] = max(1, int(raw.get('next_harvester_id') or 1))
            except (TypeError, ValueError):
                pass
        self.data = state
        return state

    def _load(self) -> dict:
        with self.lock:
            return self._load_unlocked()

    def _save_unlocked(self) -> None:
        if self.cluster_store.lock is self.lock:
            self.cluster_store.save_crafting_unlocked(self.data)
        else:
            self.cluster_store.save_crafting(self.data)

    @staticmethod
    def _empty_crafter(name: str) -> dict:
        return {
            'name': name,
            'materials': [],       # list of {'lot_id', 'family', 'planet', 'bucket', 'stats', 'qty'}
            'subcomponents': [],   # list of {'sub_id', 'kind', 'family', 'quality', 'stats', 'qty'}
            'essences': {},        # essence_id -> count
            'catalysts': {},       # catalyst_id -> count (BoP RAID-2)
            'salvage_cores': {},   # salvage_core_t1..t3 -> count
            'repair_kits': 0,
            'schematics': [],      # unlocked variant slugs
            'schematic_scrolls': {},  # tradeable blueprint_<slug> -> count
            'transponder_keys': {},   # raid_key -> count (RAID-1 single-use keys)
            're_pity': {},         # family -> int
            'specializations': [], # up to MAX_SPECIALIZATIONS (CRAFT-5)
            'harvester_deeds': 0,  # CRAFT-7 deployable frontier deeds
        }

    def _ensure_crafter_unlocked(self, name: str) -> dict:
        key = str(name or '').strip().lower()
        rec = self.data['players'].get(key)
        if not isinstance(rec, dict):
            rec = self._empty_crafter(name)
            self.data['players'][key] = rec
        else:
            tmpl = self._empty_crafter(rec.get('name') or name)
            for k, v in tmpl.items():
                if k not in rec or not isinstance(rec[k], type(v)):
                    rec[k] = v
        return rec

    def _alloc_sub_id_unlocked(self) -> str:
        idx = int(self.data.get('next_sub_id') or 1)
        self.data['next_sub_id'] = idx + 1
        return f'sc{idx:04d}'

    def _alloc_craft_id_unlocked(self) -> str:
        idx = int(self.data.get('next_craft_id') or 1)
        self.data['next_craft_id'] = idx + 1
        return f'cr{idx:05d}'

    def _alloc_order_id_unlocked(self) -> str:
        idx = int(self.data.get('next_order_id') or 1)
        self.data['next_order_id'] = idx + 1
        return f'wo{idx:04d}'

    def _alloc_harvester_id_unlocked(self) -> str:
        idx = int(self.data.get('next_harvester_id') or 1)
        self.data['next_harvester_id'] = idx + 1
        return f'hv{idx:04d}'
