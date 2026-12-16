"""Training prefix of one native environment with a private search workspace."""
from __future__ import annotations

import numpy as np
from sts2vec.schema import SIGNAL_BUFFERS, STATUS


class TrainingView:
    """Own the raw handle, exposing only the M training slots to StreamEnv and PPO.

    The facade deliberately has no native pointer table or cloning API. Native calls
    always receive the raw allocation. Search goes through its own guarded provider.
    """

    def __init__(self, raw, count: int):
        if not raw.supports_step_masked or not raw.supports_branch:
            raise ValueError("EI requires sts2vec_step_masked (ABI 3) and branch exports. Rebuild the library.")
        if raw.config["auto_reset"] or not 0 < count < raw.num_envs:
            raise ValueError("TrainingView requires auto_reset=False and a nonempty scratch region")
        self.raw, self.num_envs = raw, int(count)
        for name in ("schema", "pool", "pool_spec", "lib", "macros", "floor_step_cap", "abi_version",
                     "supports_restore_many", "supports_pool_release"):
            setattr(self, name, getattr(raw, name))
        self.config = dict(raw.config, num_envs=count)
        arrays = {k: v[:count] for k, v in raw.buffers.arrays.items()}
        arrays["episode"] = arrays["episode"].copy()
        self.buffers = _PrefixBuffers(arrays)
        self._actions = np.full(raw.num_envs, -1, np.int32)
        self._mask = np.zeros(raw.num_envs, np.uint8)
        self._starts = np.full(raw.num_envs, -1, np.int32)
        self._sync_episode()

    @property
    def threads(self):
        return self.raw.threads

    @property
    def closed(self):
        return self.raw.closed

    def _sync_episode(self):
        ep = self.buffers["episode"]
        ep[:] = self.raw.buffers["episode"][:self.num_envs]
        col = self.schema.col("episode", "episode_id")
        ids = ep[:, col]
        slots = np.arange(self.num_envs)
        ids[:] = np.where(ids > 0, (ids - slots - 1) // self.raw.num_envs * self.num_envs + slots + 1, 0)

    @property
    def obs(self):
        return {k: v for k, v in self.buffers.arrays.items() if k not in SIGNAL_BUFFERS}

    @property
    def status(self):
        return self.buffers["status"]

    def info(self, copy=False):
        self._sync_episode()
        ep = self.buffers["episode"]
        out = {k: ep[:, self.schema.col("episode", k)] for k in ("episode_id", "step_index", "start_entry")}
        out["last_episode"] = self.buffers["last_episode"]
        return {k: v.copy() if copy else v for k, v in out.items()}

    def _vector(self, value, name):
        v = np.asarray(value)
        if v.shape != (self.num_envs,):
            raise ValueError(f"{name} must have shape ({self.num_envs},), got {v.shape}")
        return v

    def step(self, actions, *, copy=False):
        a = self._vector(actions, "actions")
        if a.dtype.kind not in "iub":
            raise TypeError("actions must be integers")
        self._actions[:self.num_envs] = a
        self._mask[:] = 0
        self._mask[:self.num_envs] = 1
        self.raw.step_masked(self._actions, self._mask)
        self._sync_episode()
        sig = [self.buffers[k] for k in ("reward", "terminated", "truncated", "status")]
        return (self._obs(copy), *(v.copy() if copy else v for v in sig), self.info(copy))

    def _obs(self, copy):
        return {k: v.copy() if copy else v for k, v in self.obs.items()}

    def reset(self, mask=None, start_ids=None, *, copy=False):
        m = np.ones(self.num_envs, np.uint8) if mask is None else self._vector(mask, "mask") != 0
        starts = None if start_ids is None else self._vector(start_ids, "start_ids")
        if starts is not None and starts.dtype.kind not in "iub":
            raise TypeError("start_ids must be integers")
        self._mask[:] = 0
        self._mask[:self.num_envs] = m
        self._starts[:] = -1
        if starts is not None:
            self._starts[:self.num_envs] = starts
        self.raw.reset(self._mask, self._starts)
        self._sync_episode()
        return self._obs(copy)

    def _slots(self, slots):
        a = np.atleast_1d(np.asarray(slots))
        if a.dtype.kind not in "iu" or ((a < 0) | (a >= self.num_envs)).any():
            raise ValueError("slot outside training prefix")
        return a

    def restore_many(self, slots, entries, *, copy=False):
        self.raw.restore_many(self._slots(slots), entries)
        self._sync_episode()
        return self._obs(copy)

    def restore(self, slot, entry, *, copy=False):
        self._slots([slot])
        self.raw.restore(slot, entry)
        self._sync_episode()
        return self._obs(copy)

    def clone_determinized(self, slot: int, seed: int) -> int:
        """Determinized pool anchor clone for Harvester (100% information-parity safe; never exposes exact branch)."""
        self._slots([slot])
        return self.raw.clone_determinized(int(slot), int(seed))

    def last_error(self, slot=-1):
        if slot != -1:
            self._slots([slot])
        return self.raw.last_error(slot)

    def slot_errors(self, bits=STATUS["CONTENT_GAP"] | STATUS["SIM_ERROR"]):
        return {int(i): self.last_error(int(i)) for i in np.flatnonzero(self.status & bits)}

    def close(self):
        self.raw.close()


class _PrefixBuffers:
    def __init__(self, arrays):
        self.arrays = arrays

    def __getitem__(self, key):
        return self.arrays[key]
