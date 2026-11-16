import numpy as np
import pytest
from sts2vec import VecEnv, PoolSpec
from sts2vec.loader import ABI_FEATURES, Library


def test_step_masked_preserves_every_excluded_byte_and_state():
    with VecEnv(4, threads=2, step_cap=3, auto_reset=False, pool=PoolSpec(count=4)) as env:
        env.reset()
        for _ in range(4):
            env.step(np.zeros(4, np.int32))
        before = {k: v.copy() for k, v in env.buffers.arrays.items()}
        hashes = env.state_hash()
        errors = [env.last_error(i) for i in range(4)]
        for _ in range(3):
            env.step_masked(np.zeros(4, np.int32), [0, 0, 0, 0])
        for k, v in before.items():
            assert v.tobytes() == env.buffers[k].tobytes(), k
        np.testing.assert_array_equal(hashes, env.state_hash())
        assert errors == [env.last_error(i) for i in range(4)]
        with pytest.raises(ValueError):
            env.step_masked([0, 0, 0], [1, 1, 1, 1])
        with pytest.raises(ValueError):
            env.step_masked([0, 0, 0, 0], [1])
        for k, v in before.items():
            assert v.tobytes() == env.buffers[k].tobytes(), k


def test_full_mask_equals_existing_step():
    kw = dict(threads=2, step_cap=4, pool=PoolSpec(count=4))
    with VecEnv(4, **kw) as a, VecEnv(4, **kw) as b:
        a.reset()
        b.reset()
        for _ in range(8):
            a.step(np.zeros(4, np.int32))
            b.step_masked(np.zeros(4, np.int32), [1, 1, 1, 255])
            for k in a.buffers.arrays:
                assert a.buffers[k].tobytes() == b.buffers[k].tobytes(), k


def test_old_library_reports_missing_capability():
    lib = object.__new__(Library)
    lib._functions = {"sts2vec_abi_version": lambda: 2, "sts2vec_step_masked": None}
    assert ABI_FEATURES["step_masked"] == ("sts2vec_step_masked", 3)
    assert not lib.supports_step_masked
