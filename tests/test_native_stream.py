"""Unit tests for native in-process streaming session buffer & overlap crossfade."""

import os
import sys

import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

import native_stream as ns  # noqa: E402


def main():
    # 1. Crossfade continuity check
    ov = 4800
    a = np.ones((2, 24000), dtype=np.float32) * 0.5
    b = np.ones((2, 24000), dtype=np.float32) * 0.5
    emit0, tail0 = ns.crossfade_append(None, a, ov)
    assert emit0.shape == (2, 24000 - ov) and tail0.shape == (2, ov)
    emit1, tail1 = ns.crossfade_append(tail0, b, ov)
    assert emit1.shape == (2, 24000 - ov) and tail1.shape == (2, ov)
    assert np.allclose(emit1, 0.5, atol=1e-5), "Constant signal crossfade must preserve amplitude"

    # 2. Bounded in-memory PCM ring read/write
    sid = ns.create_session()
    s0, e0 = ns.append_pcm_chunk(sid, emit0)
    s1, e1 = ns.append_pcm_chunk(sid, emit1)
    assert (s0, e0) == (0, 19200) and (s1, e1) == (19200, 38400)
    raw, sr = ns.read_pcm_range(sid, 10000, 30000)
    assert sr == 48000 and len(raw) == 20000 * 8
    arr = np.frombuffer(raw, dtype="<f4")
    assert np.allclose(arr, 0.5, atol=1e-5)

    # 3. Stop signal check
    assert not ns.should_stop(sid)
    assert ns.request_stop(sid)
    assert ns.should_stop(sid)
    ns.finish_session(sid)

    # 4. Device equality helper check (mps vs mps:0)
    import torch

    assert ns._same_device(torch.device("mps"), torch.device("mps:0"))
    assert not ns._same_device(torch.device("cpu"), torch.device("mps:0"))

    # 5. Cache device guard restores stray CPU tensors to target device
    class _FakeWeight:
        def __init__(self, t):
            self.weight = torch.nn.Parameter(t, requires_grad=False)

    class _FakeKV:
        def __init__(self):
            self.storage = {"proj_buf": _FakeWeight(torch.zeros(2))}
            self.ctl = torch.zeros(2, dtype=torch.int32)

    fk = _FakeKV()
    target = torch.device("mps") if torch.backends.mps.is_available() else torch.device("cpu")
    ns._ensure_cache_on_device([fk], target)
    assert ns._same_device(fk.storage["proj_buf"].weight.device, target)
    assert ns._same_device(fk.ctl.device, target)

    print("ALL NATIVE STREAM TESTS PASSED")


if __name__ == "__main__":
    main()
