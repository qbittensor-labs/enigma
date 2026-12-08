# Breaking BTC Challenge

## What is it

Given a Bitcoin public key `Q = k·G` on **secp256k1** (Bitcoin's actual curve),
where the private key `k` is known to lie in the interval `[1, 2^n)`, recover
`k`. This is a scaled-down instance of the **Elliptic-Curve Discrete-Logarithm
Problem (ECDLP)** — the exact problem Bitcoin's security rests on — and it mirrors
the real "Bitcoin puzzle" transactions, whose keys are drawn from bounded
intervals and whose public keys were published.

## Why it matters

Every Bitcoin (and Ethereum) private key is protected by the assumption that
recovering `k` from `Q` is infeasible. Breaking larger intervals demonstrates
increasing capability against real-world elliptic-curve cryptography, and — unlike
lattice-based post-quantum schemes — this is precisely the cryptography that a
future quantum computer (via Shor's algorithm) would break outright.

## Status

**Live** — For current prize pools and milestones, visit the [Enigma page](https://www.qbittensorlabs.com/enigma).

## Runtime constraints

Solutions are executed by validators under these conditions:

- **Wall time:** 4 hours (14,400 seconds)
- **Network:** None (`--network none`, no internet access)
- **Platform:** `linux/amd64`
- **Compute:** NVIDIA RTX PRO 6000 (96 GB VRAM), 24 vCPU, 85 GB RAM
- **Filesystem:** Root filesystem is read-only. Use `/tmp` for scratch.
- **User:** Non-root (`miner`).
- **Output contract:** No writable `/output` volume in Docker/validator mode.
  Emit results via the stdout protocol (logs, then `SOLUTION_OUTPUT_SEPARATOR`,
  then a base64-encoded zip of `result.json` + `solve_info.json`).

## Challenge parameters

| Parameter | Description | Default |
|-----------|-------------|---------|
| `difficulty` | Interval bit-width `n`; the private key is in `[1, 2^n)` | — |
| curve | Always `secp256k1` (Bitcoin's curve) | secp256k1 |

## Input

In **validator / workbench Docker mode**, the container receives **no CLI
arguments**. A read-only directory is mounted at `/challenge_input/` containing:

| File | Description |
|------|-------------|
| `challenge_input.json` | Problem fields (see below) |

Your solver should read `/challenge_input/challenge_input.json` when no CLI
arguments are provided.

**Direct / local CLI mode** may also pass two positional arguments:

1. `<challenge_id>` — a UUID identifying the challenge instance
2. `<problem_json>` — a JSON string with the following fields:

| Field | Type | Description |
|-------|------|-------------|
| `difficulty` | int | Difficulty label (= `n`) |
| `n_bits` | int | The private key satisfies `1 <= k < 2**n_bits` |
| `curve` | str | `"secp256k1"` |
| `qx` | int | x-coordinate of the public key `Q = k·G` |
| `qy` | int | y-coordinate of the public key `Q = k·G` |

## Output

### `result.json`

```json
{
    "status": "success",
    "k": 722606608647
}
```

| Field | Type | Description |
|-------|------|-------------|
| `status` | str | `"success"` or `"failed"` |
| `k` | int or null | The recovered private key |

A solution is accepted iff `k` is an integer in `[1, min(2^n, N))` **and** it
generates the public key: `k·G == Q` (N = the secp256k1 group order; the bound is
plain `[1, 2^n)` for every funded milestone and is capped at N only at full width,
n=256). Verification is a single elliptic-curve scalar multiplication.

## Example solution — the competitive floor

`example_solution/` is **the best off-the-shelf solver**, not a toy. It wraps
**RCKangaroo** (RetiredCoder) — the state-of-the-art public GPU Pollard-kangaroo
for secp256k1 (symmetry method, K≈1.15), the same class of tool that solves the
real exposed-public-key Bitcoin puzzles. The Dockerfile builds it from source
(RCKangaroo is GPLv3 and is *not* vendored into this MIT repo); the MIT wrapper
(`breaking_btc.py`) encodes the public key, runs the solver over the interval,
and emits the solution contract. The image builds **RCKangaroo v4.0**, with
hand-tuned "turbo" GPU kernels shipped as precompiled `.cubin` files.

**Fail fast: it's win or die.** If the GPU solver can't run (no GPU, kernel fails
to load, kernel stalls, binary missing), the wrapper exits within ~40 s with a
`FAIL FAST:` reason in the log and a `failed` result. There is deliberately no
slower fallback: nothing slower can reach milestone sizes in the window, so a
fallback would only burn 4 hours of validator GPU and hide the real problem.

**The turbo kernel depends on the NVIDIA driver.** On the same RTX PRO 6000 it
ran on driver 580.178.04 and hung at 0 keys/s on driver 615.71.09 (November 2026
tests). Validators must run a driver where it works; on a bad driver every
submission fails fast, which makes the problem obvious.

**Pure Python, toy sizes only.** Below n=32 (RCKangaroo's minimum) a self-contained
pure-Python kangaroo solves the instance, so `--mode direct` and the tests run
without a GPU. `BTC_CPU_FALLBACK=1` forces it at larger n for local experiments;
validators never set it.

**Measured on the validator card** (RTX PRO 6000 Blackwell Workstation Edition,
November 2026, 123 timed solves at n=76–88, all correct):

| Build (driver) | Speed | K | n₀ (avg run = 4 h) | Passes all 5 validations |
|---|---|---|---|---|
| v4.0 turbo (580.178) — shipped | 19.4 GKeys/s | 1.18 ± 0.07 | 95.5 ± 0.2 | 94% at 93 · 56% at 94 · 1.4% at 96 |
| v3.1 portable (615.71) — comparison only, not shipped | 10.4 GKeys/s | 1.31 ± 0.08 | 93.4 ± 0.2 | 92% at 91 · 50% at 92 · 1.1% at 94 |

A submission must pass five complete validations, each with its own fresh key and
its own 4-hour window. Kangaroo run time is random, so this rule removes luck: the
stock solver reliably clears only about 3 bits below n₀. Because every solution runs
on that **same fixed GPU**, the milestone contest is about
*beating this solver on one card*, not about owning more hardware. The real levers:

- **Distinguished-point tuning** (`-dp`, via `RCK_DP`; the default is
  `n/2 - 26`, clamped to 14–32, which keeps DP overhead near 1–2%) and kernel-level work.
- Swap in a fork via `RCKANGAROO_BIN`.

Gotchas the wrapper handles, if you write your own:

- RCKangaroo **requires `-dp`** whenever `-pubkey` is given.
- RCKangaroo **always exits 0**, even on errors; detect success by parsing `PRIVATE KEY:`.
- v4.0 loads its `.cubin` kernels from the **current working directory**. The
  wrapper links them into its `/tmp` scratch dir (set `RCK_CUBIN_DIR`).
- If RCKangaroo cannot write `RESULTS.TXT` (read-only rootfs), it **sleeps forever**
  after printing the key, so stream stdout and stop it yourself.
- On GPU init failure ("Prepare failed") it keeps running at 0 keys/s instead of exiting.

> **GPU required for `--mode docker`.** The image is CUDA-based and builds a
> Blackwell-capable binary — build and run it on an NVIDIA host whose CUDA
> toolkit matches the sandbox (RTX PRO 6000 / sm_120 needs CUDA ≥ 12.8). On a
> machine without an NVIDIA GPU, use `--mode direct` with `--difficulty` below 32,
> which runs the pure-Python kangaroo.

## Testing

```bash
# Small interval, no Docker (recovers in seconds):
python -m workbench test breaking-btc --difficulty 24 --mode direct \
    --solution ./workbench/challenges/breaking_btc/example_solution/

# Full validator-equivalent run (Docker):
python -m workbench test breaking-btc --difficulty 40 \
    --solution ./workbench/challenges/breaking_btc/example_solution/
```

Use `--seed <int>` for reproducible challenge generation.
