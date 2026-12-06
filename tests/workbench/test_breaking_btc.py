# The MIT License (MIT)
# Copyright © 2026 qBitTensor Labs
#
# Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
# documentation files (the "Software"), to deal in the Software without restriction, including without limitation
# the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software,
# and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all copies or substantial portions of
# the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO
# THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL
# THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION
# OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
# DEALINGS IN THE SOFTWARE.

import pytest

from qbittensor.challenges.breaking_btc import (
    BreakingBTC, Problem, Solution, Verif,
    G, is_on_curve, scalar_mult, public_key, validate_btc_solution,
    interval_bound, SECP256K1_N,
)
from workbench.challenges.breaking_btc import generate_breaking_btc


def _instance(n=40, seed=42):
    return generate_breaking_btc(n_bits=n, difficulty=n, seed=seed)


def _load_solver():
    """Import the reference solver module (example_solution/breaking_btc.py)."""
    import importlib.util
    import pathlib

    solver_path = (
        pathlib.Path(__file__).parents[2]
        / "workbench/challenges/breaking_btc/example_solution/breaking_btc.py"
    )
    spec = importlib.util.spec_from_file_location("_btc_ref_solver", solver_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestCurve:
    def test_generator_on_curve(self):
        assert is_on_curve(G)

    def test_group_order(self):
        assert scalar_mult(SECP256K1_N, G) is None  # N·G = point at infinity

    def test_known_doubling_vector(self):
        # Well-known secp256k1 value for 2·G.
        g2 = scalar_mult(2, G)
        assert g2[0] == 0xC6047F9441ED7D6D3045406E95C07CD85C778E4B8CEF3CA7ABAC09B95C709EE5


class TestGeneration:
    def test_deterministic_with_seed(self):
        p1, v1, s1 = _instance(seed=7)
        p2, v2, s2 = _instance(seed=7)
        assert s1 == s2
        assert p1.to_dict() == p2.to_dict()
        assert v1.to_dict() == v2.to_dict()

    def test_key_in_interval(self):
        p, v, _ = _instance(n=40)
        assert 1 <= v.k < 2 ** 40

    def test_public_key_matches(self):
        p, v, _ = _instance()
        assert public_key(v.k) == (p.qx, p.qy)

    def test_bad_n_rejected(self):
        with pytest.raises(ValueError):
            BreakingBTC(difficulty=300, n_bits=300).generate(1)


class TestSecretNonLeakage:
    def test_problem_has_no_private_key(self):
        p, _, _ = _instance()
        d = p.to_dict()
        assert "k" not in d
        assert set(d.keys()) == {"difficulty", "n_bits", "curve", "qx", "qy"}


class TestVerification:
    def test_true_key_accepted(self):
        p, v, _ = _instance()
        ok, reason = validate_btc_solution(Solution("success", v.k), v)
        assert ok, reason

    def test_wrong_key_rejected(self):
        p, v, _ = _instance()
        ok, _ = validate_btc_solution(Solution("success", v.k ^ 1), v)
        assert not ok

    def test_out_of_interval_rejected(self):
        p, v, _ = _instance(n=40)
        ok, _ = validate_btc_solution(Solution("success", v.k + 2 ** 40), v)
        assert not ok

    def test_zero_rejected(self):
        p, v, _ = _instance()
        ok, _ = validate_btc_solution(Solution("success", 0), v)
        assert not ok

    def test_key_plus_order_rejected(self):
        # k + N generates the same point but is out of interval -> rejected.
        p, v, _ = _instance()
        ok, _ = validate_btc_solution(Solution("success", v.k + SECP256K1_N), v)
        assert not ok

    def test_failed_status_rejected(self):
        p, v, _ = _instance()
        ok, _ = validate_btc_solution(Solution("failed", None), v)
        assert not ok


class TestSatoshiLine:
    """The full-width top rung (n=256) must model keys as [1, N), not [1, 2^256)."""

    def test_interval_bound_caps_at_group_order(self):
        assert interval_bound(40) == 2 ** 40
        assert interval_bound(255) == 2 ** 255
        assert interval_bound(256) == SECP256K1_N  # capped, not 2**256

    def test_full_width_key_is_a_valid_private_key(self):
        # A Satoshi-Line key is a genuine secp256k1 private key in [1, N).
        p, v, _ = _instance(n=256, seed=99)
        assert 1 <= v.k < SECP256K1_N
        assert public_key(v.k) == (p.qx, p.qy)
        ok, reason = validate_btc_solution(Solution("success", v.k), v)
        assert ok, reason

    def test_second_representative_rejected_at_full_width(self):
        # k + N generates the same Q but is >= N, so the capped interval rejects
        # it — uniqueness holds even at n=256.
        p, v, _ = _instance(n=256, seed=99)
        ok, _ = validate_btc_solution(Solution("success", v.k + SECP256K1_N), v)
        assert not ok


class TestLiveSetupContract:
    """The validator calls every setup handler with submission_id=."""

    def test_setup_accepts_submission_id_and_hides_key(self, tmp_path):
        import json
        from pathlib import Path

        from qbittensor.challenges.breaking_btc import public_key
        from qbittensor.validator.solution.challenge_inputs.breaking_btc_setup import (
            breaking_btc_setup,
        )

        mount = tmp_path / "challenge_input_mount"
        mount.mkdir()
        path = breaking_btc_setup(
            str(mount),
            {"difficulty": 16},
            platform_client=None,
            milestone_id="ms-1",
            challenge_id="cid-1",
            submission_id="sub-1",
        )
        problem = json.loads(Path(path).read_text(encoding="utf-8"))
        assert "k" not in problem
        assert problem["n_bits"] == 16
        assert not (mount / "verif.json").exists()

        verif = json.loads((tmp_path / "verif.json").read_text(encoding="utf-8"))
        assert 1 <= verif["k"] < 2 ** 16
        assert public_key(verif["k"]) == (problem["qx"], problem["qy"])


class TestHostileInput:
    def test_enormous_integer_rejected(self):
        p, v, _ = _instance()
        ok, _ = validate_btc_solution(Solution("success", 10 ** 200), v)
        assert not ok

    def test_non_integer_rejected(self):
        p, v, _ = _instance()
        ok, _ = validate_btc_solution(Solution("success", "abc"), v)
        assert not ok


class TestReferenceSolverWrapper:
    """The reference solver wraps off-the-shelf RCKangaroo (GPU) with a
    pure-Python fallback. These cover the wrapper's GPU-free logic."""

    def test_load_input_from_mount_file(self, tmp_path):
        mod = _load_solver()
        p, _, _ = _instance(n=40, seed=3)
        payload = {"challenge_id": "cid-mount", **p.to_dict()}
        path = tmp_path / "challenge_input.json"
        path.write_text(__import__("json").dumps(payload), encoding="utf-8")

        challenge_id, loaded = mod._load_input(["breaking_btc.py"], input_path=str(path))
        assert challenge_id == "cid-mount"
        assert loaded.n_bits == p.n_bits
        assert loaded.qx == p.qx and loaded.qy == p.qy

    def test_load_input_cli_still_works(self):
        mod = _load_solver()
        p, _, _ = _instance(n=24, seed=4)
        challenge_id, loaded = mod._load_input(
            ["breaking_btc.py", "cid-cli", p.to_json()]
        )
        assert challenge_id == "cid-cli"
        assert loaded.to_dict() == p.to_dict()

    def test_load_input_missing_mount_errors(self):
        mod = _load_solver()
        with pytest.raises(FileNotFoundError):
            mod._load_input(["breaking_btc.py"], input_path="/no/such/challenge_input.json")

    def test_compressed_pubkey_known_generator(self):
        mod = _load_solver()
        # Compressed form of G (k=1) is the canonical secp256k1 generator pubkey.
        from qbittensor.challenges.breaking_btc import SECP256K1_GX, SECP256K1_GY
        hexpub = mod.compressed_pubkey(SECP256K1_GX, SECP256K1_GY)
        assert hexpub == "0279be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798"

    def test_compressed_pubkey_parity_prefix(self):
        mod = _load_solver()
        p, v, _ = _instance()
        hexpub = mod.compressed_pubkey(p.qx, p.qy)
        assert hexpub[:2] == ("02" if p.qy % 2 == 0 else "03")
        assert hexpub[2:] == f"{p.qx:064x}"

    def test_extract_key_finds_true_key_among_decoys(self):
        mod = _load_solver()
        p, v, _ = _instance(n=40)
        blob = (
            "deadbeef\n"
            f"some noise 0000{v.k:x} and the key {v.k:x} appears here\n"
            "cafebabe0000\n"
        )
        assert mod._extract_key(blob, p.qx, p.qy, 40) == v.k

    def test_extract_key_rejects_blob_without_key(self):
        mod = _load_solver()
        p, v, _ = _instance(n=40)
        assert mod._extract_key("deadbeef cafebabe 12345678", p.qx, p.qy, 40) is None

    def test_default_dp_rule(self):
        mod = _load_solver()
        assert mod.default_dp(96) == 22
        assert mod.default_dp(76) == 14   # clamped to RCKangaroo's minimum
        assert mod.default_dp(64) == 14
        assert mod.default_dp(170) == 32  # clamped to RCKangaroo's maximum

    def test_gpu_path_with_fake_rckangaroo(self, monkeypatch, tmp_path):
        """End-to-end wrapper run against a fake binary that mimics RCKangaroo:
        it requires -dp and a .cubin in its cwd, prints the key, then hangs
        (as the real binary does when RESULTS.TXT is not writable)."""
        import os
        import stat
        import time

        mod = _load_solver()
        p, v, _ = _instance(n=40, seed=11)

        cubins = tmp_path / "cubins"
        cubins.mkdir()
        (cubins / "kernel_sm120.cubin").write_bytes(b"fake")

        fake = tmp_path / "rckangaroo"
        fake.write_text(
            "#!/usr/bin/env python3\n"
            "import os, sys, time\n"
            "a = sys.argv[1:]\n"
            "if '-dp' not in a:\n"
            "    print('error: you must also specify -dp, -range and -start options'); sys.exit(0)\n"
            "if not os.path.exists('kernel_sm120.cubin'):\n"
            "    print('error: cannot load cubin'); sys.exit(0)\n"
            "print('MAIN: Speed: 20000 MKeys/s, Err: 0, DPs: 1K/2K', flush=True)\n"
            f"print('PRIVATE KEY: {v.k:064X}', flush=True)\n"
            "time.sleep(120)\n"
        )
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)

        monkeypatch.setattr(mod, "RCKANGAROO_BIN", str(fake))
        monkeypatch.setenv("RCK_CUBIN_DIR", str(cubins))
        monkeypatch.setenv("RCK_SCRATCH", str(tmp_path))
        monkeypatch.delenv("RCK_DP", raising=False)

        t0 = time.time()
        k = mod._solve_rckangaroo(p, log=lambda *_: None)
        assert k == v.k
        assert time.time() - t0 < 30  # did not wait for the hang

    def test_gpu_path_reports_missing_cubin(self, monkeypatch, tmp_path):
        import stat

        mod = _load_solver()
        p, _, _ = _instance(n=40, seed=12)
        fake = tmp_path / "bin" / "rckangaroo"
        fake.parent.mkdir()
        fake.write_text(
            "#!/usr/bin/env python3\n"
            "import os\n"
            "print('ok' if os.path.exists('kernel_sm120.cubin') else 'error: cannot load cubin')\n"
        )
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        monkeypatch.setattr(mod, "RCKANGAROO_BIN", str(fake))
        monkeypatch.delenv("RCK_CUBIN_DIR", raising=False)
        monkeypatch.setenv("RCK_SCRATCH", str(tmp_path))

        seen = []
        assert mod._solve_rckangaroo(p, log=seen.append) is None
        assert any("cannot load cubin" in s for s in seen)

    def test_stalled_kernel_fails_fast(self, monkeypatch, tmp_path):
        """The v4 turbo kernel hangs at 0 MKeys/s on some drivers. Win or die:
        the solver must abort quickly and return no key, not run out the clock
        or drop to a slower path."""
        import stat
        import time

        mod = _load_solver()
        p, _, _ = _instance(n=40, seed=13)
        stalled = tmp_path / "turbo"
        stalled.write_text(
            "#!/usr/bin/env python3\n"
            "import time\n"
            "for _ in range(50):\n"
            "    print('MAIN: Speed: 0 MKeys/s, Err: 0, DPs: 0K/271K', flush=True)\n"
            "    time.sleep(0.05)\n"
            "time.sleep(120)\n"
        )
        stalled.chmod(stalled.stat().st_mode | stat.S_IEXEC)
        monkeypatch.setattr(mod, "RCKANGAROO_BIN", str(stalled))
        monkeypatch.setenv("RCK_SCRATCH", str(tmp_path))
        monkeypatch.delenv("BTC_CPU_FALLBACK", raising=False)

        seen = []
        t0 = time.time()
        assert mod.solve(p, log=seen.append) is None
        assert time.time() - t0 < 30
        assert any("stalled" in s for s in seen)
        assert any(s.startswith("FAIL FAST") for s in seen)

    def test_no_gpu_at_real_size_fails_fast(self, monkeypatch):
        """At n >= 32 a missing GPU solver is a failure, not a cue to run the
        pure-Python kangaroo for hours."""
        import time

        mod = _load_solver()
        p, _, _ = _instance(n=40, seed=14)
        monkeypatch.setattr(mod, "RCKANGAROO_BIN", "/nonexistent/rckangaroo")
        monkeypatch.delenv("BTC_CPU_FALLBACK", raising=False)
        seen = []
        t0 = time.time()
        assert mod.solve(p, log=seen.append) is None
        assert time.time() - t0 < 5
        assert any(s.startswith("FAIL FAST") for s in seen)

    @pytest.mark.slow
    def test_cpu_fallback_is_opt_in_for_local_testing(self, monkeypatch):
        mod = _load_solver()
        p, v, _ = _instance(n=32, seed=15)
        monkeypatch.setattr(mod, "RCKANGAROO_BIN", "/nonexistent/rckangaroo")
        monkeypatch.setenv("BTC_CPU_FALLBACK", "1")
        assert mod.solve(p, log=lambda *_: None) == v.k

    def test_solve_returns_gpu_key(self, monkeypatch, tmp_path):
        """solve() uses the GPU key directly when RCKangaroo succeeds."""
        import stat

        mod = _load_solver()
        p, v, _ = _instance(n=48, seed=16)
        cubins = tmp_path / "cubins"
        cubins.mkdir()
        (cubins / "kernel_sm120.cubin").write_bytes(b"fake")
        fake = tmp_path / "rckangaroo"
        fake.write_text(
            "#!/usr/bin/env python3\n"
            f"print('PRIVATE KEY: {v.k:X}', flush=True)\n"
        )
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        monkeypatch.setattr(mod, "RCKANGAROO_BIN", str(fake))
        monkeypatch.setenv("RCK_CUBIN_DIR", str(cubins))
        monkeypatch.setenv("RCK_SCRATCH", str(tmp_path))
        assert mod.solve(p, log=lambda *_: None) == v.k

    def test_toy_size_uses_pure_python_without_gpu(self, monkeypatch):
        mod = _load_solver()
        # Below RCKangaroo's 32-bit minimum the pure-Python kangaroo is used,
        # so local tests run without a GPU.
        monkeypatch.setattr(mod, "RCKANGAROO_BIN", "/nonexistent/rckangaroo")
        monkeypatch.delenv("BTC_CPU_FALLBACK", raising=False)
        p, v, _ = _instance(n=20, seed=7)
        k = mod.solve(p, log=lambda *_: None)
        assert k == v.k


@pytest.mark.slow
class TestEndToEndSolve:
    def test_reference_pure_python_recovers_toy_key(self, monkeypatch):
        mod = _load_solver()
        monkeypatch.setattr(mod, "RCKANGAROO_BIN", "/nonexistent/rckangaroo")
        p, v, _ = _instance(n=24, seed=1234)
        k = mod.solve(p, log=lambda *_: None)
        assert k == v.k
