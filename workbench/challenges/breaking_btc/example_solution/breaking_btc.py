#!/usr/bin/env python3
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

"""
Breaking BTC reference solver — the best off-the-shelf baseline.

This is the *competitive floor*, not a toy. It runs the state-of-the-art public
GPU solver for interval ECDLP on secp256k1 and wraps it in the challenge's
input/output contract.

  Solver   — RCKangaroo v4.0 (RetiredCoder): SOTA Pollard-kangaroo with the
             symmetry method (K≈1.15), built from source in the Docker image
             (GPLv3; see Dockerfile). Measured on the validator's RTX PRO 6000:
             19.4 GKeys/s, average run fills the 4-hour budget at n≈95.5.

  Fail fast — it is win or die. If the GPU solver cannot run (no GPU, kernel
             fails to load, kernel stalls, binary missing), the solver exits
             within ~40 s with a "FAIL FAST:" reason instead of burning the
             4-hour window on a slower path that cannot reach milestone sizes.

  Toy sizes — below n=32 (RCKangaroo's minimum) a self-contained pure-Python
             kangaroo is used, so local `--mode direct` and tests run without a
             GPU. BTC_CPU_FALLBACK=1 forces it at larger n for local experiments
             only; validators never set it.

Where the milestone contest actually lives is in *beating* this floor on the
fixed hardware: distinguished-point tuning and kernel-level work. Wire your
improvements into ``_solve_rckangaroo`` (or swap the binary) and keep the
output contract.

Usage:
  Docker / validator: no CLI args; read /challenge_input/challenge_input.json
  Direct: python breaking_btc.py <challenge_id> <JSON-encoded Problem>
"""

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

try:
    from enigma_challenges.breaking_btc import (
        Problem, Solution, G, point_add, scalar_mult, public_key, SECP256K1_N,
    )
    from enigma_challenges.solution_output import (
        RESULT_JSON_FILENAME, SOLVE_INFO_JSON_FILENAME,
        build_solution_result_zip, write_solution_output,
    )
except ImportError:  # pragma: no cover - direct/dev mode
    from qbittensor.challenges.breaking_btc import (
        Problem, Solution, G, point_add, scalar_mult, public_key, SECP256K1_N,
    )
    from qbittensor.challenges.solution_output import (
        RESULT_JSON_FILENAME, SOLVE_INFO_JSON_FILENAME,
        build_solution_result_zip, write_solution_output,
    )

# Validator / workbench Docker mount (no CLI args). Direct mode still passes
# <challenge_id> <JSON Problem> on the command line.
CHALLENGE_INPUT_JSON_PATH = "/challenge_input/challenge_input.json"


def _load_input(argv: list[str], input_path: str | None = None) -> tuple[str, Problem]:
    """CLI args for direct mode; /challenge_input mount for Docker."""
    if len(argv) == 3:
        return argv[1].strip(), Problem.from_json(argv[2].strip())

    path = Path(input_path or CHALLENGE_INPUT_JSON_PATH)
    if not path.is_file():
        raise FileNotFoundError(
            "Breaking BTC input not found: pass "
            "'<challenge_id> <JSON Problem>' as CLI args or provide "
            f"{CHALLENGE_INPUT_JSON_PATH} on the challenge input mount."
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    challenge_id = str(data.get("challenge_id") or "unknown")
    problem = Problem(
        difficulty=int(data["difficulty"]),
        n_bits=int(data["n_bits"]),
        curve=str(data.get("curve") or "secp256k1"),
        qx=int(data["qx"]),
        qy=int(data["qy"]),
    )
    return challenge_id, problem


# Default location of the RCKangaroo binary built by the Dockerfile (CMake puts it
# in build/bin/). Overridable so miners can point at their own build / fork.
RCKANGAROO_BIN = os.environ.get(
    "RCKANGAROO_BIN", "/app/RCKangaroo/build/bin/rckangaroo"
)

# RCKangaroo supports interval bit-ranges in [32, 170] and DP bits in [14, 32].
RCK_MIN_RANGE = 32
RCK_MAX_RANGE = 170
RCK_MIN_DP = 14
RCK_MAX_DP = 32

# RCKangaroo loads its precompiled GPU kernel from the *current working directory*
# (not the executable's directory). We run it in a writable scratch dir, so these
# files must be linked in there or the GPU path fails to start.
RCK_CUBINS = ("kernel_sm120.cubin", "kernel_sm89.cubin")

# Matches RCKangaroo's success line: "PRIVATE KEY: <hex>" and its ~10 s stats line.
_PRIVATE_KEY_RE = re.compile(r"PRIVATE KEY:\s*([0-9a-fA-F]+)")
_SPEED_RE = re.compile(r"Speed:\s*(\d+)\s*MKeys/s")
# Consecutive 0-MKeys/s stats lines (one per ~10 s) before a run counts as stalled.
RCK_STALL_LINES = int(os.environ.get("RCK_STALL_LINES", "4"))


def default_dp(n_bits: int) -> int:
    """Distinguished-point bits for an interval of width 2^n.

    RCKangaroo requires -dp whenever -pubkey is given. With ~2^20 kangaroos on a
    ~180-SM Blackwell card, dp = n/2 - 26 keeps DP overhead near 1-2% while
    holding the DP table to ~2^26 entries (a few GB of RAM). Override with RCK_DP.
    """
    return max(RCK_MIN_DP, min(RCK_MAX_DP, n_bits // 2 - 26))


def _find_cubin_dir(binary: str) -> str | None:
    """Locate the directory holding RCKangaroo's .cubin kernels."""
    bin_dir = os.path.dirname(os.path.abspath(binary))
    candidates = [
        os.environ.get("RCK_CUBIN_DIR"),
        bin_dir,
        os.path.dirname(bin_dir),                    # e.g. build/
        os.path.dirname(os.path.dirname(bin_dir)),   # e.g. repo root (build/bin/..)
    ]
    for d in candidates:
        if d and any(os.path.isfile(os.path.join(d, c)) for c in RCK_CUBINS):
            return d
    return None


def _stage_workdir(binary: str, log=None) -> str:
    """Create a writable scratch dir with the kernels linked in."""
    root = os.environ.get("RCK_SCRATCH", "/tmp")
    workdir = tempfile.mkdtemp(prefix="rck-", dir=root if os.path.isdir(root) else None)
    cubin_dir = _find_cubin_dir(binary)
    if cubin_dir is None:
        if log:
            log("WARNING: no RCKangaroo .cubin kernels found (set RCK_CUBIN_DIR); "
                "the GPU path will likely fail.")
        return workdir
    for c in RCK_CUBINS:
        src = os.path.join(cubin_dir, c)
        if os.path.isfile(src):
            os.symlink(src, os.path.join(workdir, c))
    return workdir


def _printlog(msg: str) -> None:
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    print(f"[{ts}] {msg}", flush=True)


def compressed_pubkey(qx: int, qy: int) -> str:
    """SEC1-compressed public key hex (02/03 prefix + 32-byte x)."""
    prefix = "02" if qy % 2 == 0 else "03"
    return prefix + f"{qx:064x}"


def _extract_key(text: str, qx: int, qy: int, n_bits: int) -> int | None:
    """Scan solver output for a hex token that is the private key for Q.

    Robust to RCKangaroo's exact RESULTS.TXT / stdout format: every hex token is
    tested against the curve, so only a key that actually generates Q (and lies
    in the declared interval) is accepted.
    """
    Q = (qx, qy)
    ub = min(1 << n_bits, SECP256K1_N)
    for tok in set(re.findall(r"[0-9a-fA-F]{2,64}", text)):
        try:
            k = int(tok, 16)
        except ValueError:
            continue
        if 1 <= k < ub and public_key(k) == Q:
            return k
    return None


def _rckangaroo_available(binary: str) -> bool:
    return bool(shutil.which(binary)) or os.path.exists(binary)


def _solve_rckangaroo(problem: Problem, log=_printlog) -> int | None:
    """Solve with RCKangaroo v4.0 (GPU). Returns k, or None on any failure.

    The v4 turbo kernel is hand-tuned SASS and depends on the NVIDIA driver
    (observed on the same RTX PRO 6000: ~19.4 GKeys/s on driver 580.178, hangs at
    0 MKeys/s on 615.71). A stalled or failed kernel is detected within ~40 s so
    the caller can fail fast.
    """
    n = int(problem.n_bits)
    if not (RCK_MIN_RANGE <= n <= RCK_MAX_RANGE):
        log(f"n={n} outside RCKangaroo range [{RCK_MIN_RANGE}, {RCK_MAX_RANGE}].")
        return None
    binary = RCKANGAROO_BIN
    if not _rckangaroo_available(binary):
        log(f"RCKangaroo binary not found at {binary}.")
        return None
    return _run_rckangaroo(binary, problem, n, log)


def _run_rckangaroo(binary: str, problem: Problem, n: int, log) -> int | None:
    """One RCKangaroo run. Returns k, or None on failure or a stalled GPU kernel."""
    pub = compressed_pubkey(problem.qx, problem.qy)
    dp = int(os.environ.get("RCK_DP") or default_dp(n))
    # The planted key lives in [1, 2^n); search the interval [0, 2^n).
    args = [binary, "-dp", str(dp), "-range", str(n), "-start", "0", "-pubkey", pub]

    # RCKangaroo writes RESULTS.TXT to (and loads its .cubin kernels from) its
    # working directory; the runtime rootfs is read-only, so use a staged scratch
    # dir. If RESULTS.TXT cannot be written, RCKangaroo sleeps forever after
    # printing the key, so we stream stdout and stop it as soon as we have the key.
    workdir = _stage_workdir(binary, log=log)
    log(
        f"Launching RCKangaroo ({binary}): range={n} dp={dp} pubkey={pub[:10]}…"
    )
    try:
        proc = subprocess.Popen(
            args, cwd=workdir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1,
        )
    except Exception as err:
        log(f"RCKangaroo invocation error: {err}")
        return None

    # No wall-clock timeout here: the validator enforces the 4-hour budget by
    # killing the container.
    lines: list[str] = []
    k = None
    last_progress = 0.0
    zero_speed = 0
    saw_progress = False
    try:
        for line in proc.stdout:
            lines.append(line)
            m = _PRIVATE_KEY_RE.search(line)
            if m:
                k = _extract_key(m.group(1), problem.qx, problem.qy, n)
                if k is not None:
                    break
            low = line.lower()
            if "prepare failed" in low:
                log(f"RCKangaroo: {line.strip()} -> GPU init failed; aborting.")
                break
            sm = _SPEED_RE.search(line)
            if sm:
                if int(sm.group(1)) > 0:
                    saw_progress = True
                else:
                    zero_speed += 1
                    if not saw_progress and zero_speed >= RCK_STALL_LINES:
                        log("RCKangaroo: GPU kernel stalled (0 MKeys/s); aborting.")
                        break
            if "error" in low or "warning" in low:
                log(f"RCKangaroo: {line.strip()}")
            elif sm and time.time() - last_progress >= 60:
                log(f"RCKangaroo: {line.strip()}")
                last_progress = time.time()
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()

    if k is None:
        # Last resort: scan everything we saw plus RESULTS.TXT.
        blob = "".join(lines)
        results_path = os.path.join(workdir, "RESULTS.TXT")
        if os.path.exists(results_path):
            try:
                blob += "\n" + Path(results_path).read_text(errors="ignore")
            except OSError:
                pass
        m = _PRIVATE_KEY_RE.search(blob)
        k = _extract_key(m.group(1) if m else blob, problem.qx, problem.qy, n)

    if k is not None:
        log("Private key recovered via RCKangaroo (GPU).")
    else:
        tail = "".join(lines[-20:]).strip() or "(no output)"
        log("RCKangaroo produced no verifiable key; last output:\n" + tail)
    return k


# ---------------------------------------------------------------------------
# Pure-Python kangaroo — self-contained interval kangaroo (no GPU, no deps).
# Correct but ~40 bits weaker than the GPU path. Used only for toy sizes below
# RCKangaroo's 32-bit minimum (local `--mode direct`, tests) or when
# BTC_CPU_FALLBACK=1 is set for local experiments. Never a fallback in validation.
# ---------------------------------------------------------------------------
def kangaroo(Q, n_bits: int, max_steps: int | None = None, log=_printlog):
    """Interval Pollard-kangaroo on secp256k1. Returns k in [1, 2^n) or None."""
    W = 1 << n_bits
    if max_steps is None:
        max_steps = int(64 * math.isqrt(W)) + 1000

    b = max(1, n_bits // 2 + 5)
    jump_d = [1 << (i % b) for i in range(max(8, b))]
    jump_p = [scalar_mult(d, G) for d in jump_d]
    K = len(jump_d)

    dp_bits = max(1, n_bits // 2 - 5)
    dp_mask = (1 << dp_bits) - 1

    table: dict[tuple[int, int], tuple[bool, int]] = {}

    tame_p, tame_d = scalar_mult(W, G), W
    wild_p, wild_d = Q, 0

    steps = 0
    while steps < max_steps:
        for is_tame in (True, False):
            if is_tame:
                P, d = tame_p, tame_d
            else:
                P, d = wild_p, wild_d
            if P is not None and (P[0] & dp_mask) == 0:
                found = table.get(P)
                if found is not None and found[0] != is_tame:
                    t_d = d if is_tame else found[1]
                    w_d = found[1] if is_tame else d
                    k = (t_d - w_d) % SECP256K1_N
                    if 1 <= k < W and public_key(k) == Q:
                        return k
                elif found is None:
                    table[P] = (is_tame, d)
            j = (P[0] % K) if P is not None else 0
            if is_tame:
                tame_p = point_add(tame_p, jump_p[j])
                tame_d += jump_d[j]
            else:
                wild_p = point_add(wild_p, jump_p[j])
                wild_d += jump_d[j]
        steps += 1
        if log and steps % 500000 == 0:
            log(f"  pure-Python kangaroo: {steps:,} rounds, {len(table):,} distinguished points")

    return None


def solve(problem: Problem, log=_printlog):
    n = int(problem.n_bits)
    log(f"Recovering private key on secp256k1: interval [1, 2^{n}), "
        f"expected work ~2^{n // 2} EC ops")

    if n >= RCK_MIN_RANGE:
        k = _solve_rckangaroo(problem, log=log)
        if k is not None:
            return int(k)
        if os.environ.get("BTC_CPU_FALLBACK") != "1":
            # Win or die: no slower path can reach milestone sizes in the window,
            # so stop now and make the failure obvious instead of burning 4 hours.
            log("FAIL FAST: the GPU solver did not produce a key (see RCKangaroo "
                "output above). Exiting now rather than running out the clock.")
            return None
        log("BTC_CPU_FALLBACK=1: using the pure-Python kangaroo (local testing only).")
    else:
        log(f"n={n} is below RCKangaroo's {RCK_MIN_RANGE}-bit minimum; "
            "using the pure-Python kangaroo (toy size).")

    Q = (problem.qx, problem.qy)
    k = kangaroo(Q, n, log=log)
    if k is not None:
        log("Private key recovered (pure Python).")
        return int(k)
    return None


def main() -> None:
    try:
        challenge_id, problem = _load_input(sys.argv)
    except Exception as err:
        print(f"Error loading Breaking BTC input:\n{err}")
        sys.exit(1)

    timestamp_start = datetime.now(timezone.utc).isoformat()
    start_time = time.time()
    _printlog(f"Starting Breaking BTC challenge: {challenge_id}")

    try:
        k = solve(problem)
    except Exception as err:
        _printlog(f"Solver error: {err}")
        k = None

    solve_time = time.time() - start_time

    if k is not None:
        _printlog(f"SUCCESS in {solve_time:.2f}s")
        solution = Solution("success", k)
    else:
        _printlog(f"FAILED after {solve_time:.2f}s")
        solution = Solution("failed", None)

    result_json = json.dumps(solution.to_dict(), indent=2)
    solve_info_json = json.dumps({
        "solution_status": solution.status,
        "challenge_id": challenge_id,
        "timestamp_utc": timestamp_start,
        "solve_time_seconds": solve_time,
        "curve": problem.curve,
        "n_bits": problem.n_bits,
    })

    output_dir = os.environ.get("OUTPUT_DIR")
    if output_dir:
        try:
            Path(output_dir).mkdir(exist_ok=True)
            Path(output_dir, RESULT_JSON_FILENAME).write_text(result_json)
            Path(output_dir, SOLVE_INFO_JSON_FILENAME).write_text(solve_info_json)
        except OSError:
            pass

    zip_bytes = build_solution_result_zip(result_json, solve_info_json)
    write_solution_output(zip_bytes)

    os._exit(0 if solution.status == "success" else 1)


if __name__ == "__main__":
    main()
