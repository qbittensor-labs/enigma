# Breaking BTC — Challenge Proposal

**Author:** (draft for Bob / qBitTensor Labs)
**Status:** Proposal — implemented on `feature/breaking-btc`
**Sibling challenges:** Breaking RSA (live), Breaking PQC (proposed)

---

## 1. One-sentence pitch

Breaking RSA asks *"how big a semiprime can classical hardware factor in 4 hours?"* and Breaking PQC asks the same of the lattice math replacing RSA — **Breaking BTC asks it of the elliptic-curve math that secures Bitcoin:** on Bitcoin's own curve (secp256k1), how large a private-key interval can the network crack in 4 hours on one GPU?

The result is a live, public, incentivized measurement of the real-world hardness of the ECDLP — the single assumption protecting well over a trillion dollars of digital assets — and the one piece of deployed cryptography we *know* a quantum computer will eventually break.

---

## 2. Why this is the right challenge (and why now)

- **The stakes are singular.** secp256k1 secures Bitcoin (~$1.3–1.6T) and Ethereum. Its entire security is the hardness of one problem: recover `k` from the public key `Q = k·G` (the Elliptic-Curve Discrete-Logarithm Problem).
- **It is the crypto quantum computers break first.** Unlike ML-KEM (quantum-*resistant*), ECC falls completely to **Shor's algorithm**. Resource estimates for a full break of secp256k1 have fallen fast: ~13M physical qubits for a one-day break (Webber et al. 2022) → **≤1,200–1,450 logical qubits, <500k physical qubits, ~18–23 minutes** (Babbush et al., Google Quantum AI, March 2026). Still far from today's hardware, but the migration clock is running, and **"harvest-now, decrypt-later"** already applies: **>1.7M BTC** sit in P2PK outputs alone (~2.3M BTC of dormant quantum-vulnerable coins across all script types, per the same paper), with reused addresses exposing more — directly attackable the moment the tools exist.
- **There is a real, public frontier to extend.** The "Bitcoin puzzle" transactions publish private keys drawn from bounded intervals; the exposed-public-key puzzles (#120, #125, #130 solved; **#135 solved July 2026**, reportedly ~5 months on ~200 GPUs with RCKangaroo) are solved with **Pollard's kangaroo** on GPU pools. Breaking BTC formalizes that frontier onto fixed hardware and a fixed clock, and makes it a standing, funded contest.

Where Breaking PQC measures the margin of the cryptography we're *adopting*, **Breaking BTC measures the exposure of the cryptography we're still *relying on*** — and puts a number on how close the quantum cliff really is.

---

## 3. What we break, precisely

**The target:** interval ECDLP on **secp256k1** (Bitcoin's real curve; `y² = x³ + 7`).

> Given the public key `Q = k·G`, with the private key `k` known to lie in `[1, 2ⁿ)`, recover `k`.

- **Curve fixed** to secp256k1 — maximum authenticity ("this is literally the math on every Bitcoin").
- **Difficulty = n**, the interval bit-width. A Pollard-kangaroo attack costs ~`2^(n/2)` elliptic-curve operations, so difficulty scales exactly like RSA bit-size and PQC dimension.
- **Public key is exposed** in the problem (as in the every-5th Bitcoin-puzzle addresses), so the challenge is the interval ECDLP, not a hash pre-image.

This mirrors the real Bitcoin puzzle exactly, dialed down to a breakable interval and then climbing back toward Bitcoin's full 256-bit keys.

---

## 4. Why verification is bulletproof

Verification is a **single elliptic-curve scalar multiplication**. A submitted key `k` is accepted iff:

1. `k` is an integer in `[1, 2ⁿ)`; **and**
2. it generates the public key: `k·G == Q`; **and**
3. it equals the planted key.

Because `G` generates a **prime-order** group, the discrete log is **unique** in `[1, N)` (N = the group order). Keys are drawn from `[1, min(2ⁿ, N))`, so the interval is always a subset of `[1, N)` — even the full-width Satoshi Line is modeled as Bitcoin's real keyspace `[1, N)`, not `[1, 2²⁵⁶)`, which would overshoot `N` and admit two representatives of the same key. With that cap, (1)+(2) alone already pin `k` down with certainty (no probabilistic argument needed, unlike the lattice case); (3) is defense-in-depth making a false accept impossible. There is no simulator, no floating point, no tolerance. It is at least as clean as `p·q == N`, and the uniqueness is exact rather than heuristic. The public key reveals nothing without solving the ECDLP, so exposing `Q` is safe (it is, after all, a *public* key).

---

## 5. The milestone ladder (difficulty = interval bit-width)

Calibrated to real records: single high-end GPU kangaroo (K≈1.15·√W) clears ~2⁹⁰ in ~1 h and ~2⁹⁴–2⁹⁶ in ~4 h; ≥2¹⁰⁰ needs days; the pool-solved puzzles (#125/#130) required distributed effort.

| Milestone | Interval `n` | Kangaroo work `≈2^(n/2)` | Expected regime | Role |
|-----------|--------------|--------------------------|-----------------|------|
| **BTC-1** | 64  | 2³² | seconds–minutes, one GPU | On-ramp |
| **BTC-2** | 80  | 2⁴⁰ | minutes, one GPU | Calibration |
| **BTC-3** | 90  | 2⁴⁵ | ~1 h, one GPU | Approaching frontier |
| **BTC-4** | 96  | 2⁴⁸ | ~4 h, one high-end GPU (n≈94–96) — the frontier | Frontier |
| **BTC-5** | 110 | 2⁵⁵ | days–weeks / a rig | Beyond single-GPU reach |
| **BTC-6** | 130 | 2⁶⁵ | pool-scale (matches puzzle #130) | Pool frontier |
| **The Satoshi Line** | 256 | 2¹²⁸ | full secp256k1 keyspace `[1, N)` | Standing bounty — civilization-level |

Only the upper rungs are genuine cryptanalysis; BTC-1/BTC-2 are on-ramps that reproduce trivially-solvable intervals to validate solvers and seed the board. A **minimum floor of n ≥ 64** is enforced for funded milestones (the setup warns below it). The 4-hour wall-clock figures are calibrated to the validator sandbox card (**RTX PRO 6000 Blackwell**, ~1.5–2× an RTX 4090 for kangaroo); on a 4090-class card BTC-4 sits nearer n≈94. Keys at every rung are drawn from `[1, min(2ⁿ, N))`, so the top rung is Bitcoin's real keyspace `[1, N)`.

---

## 6. How it drops into the framework (near-zero new plumbing)

Implemented on `feature/breaking-btc`, reusing the entire challenge/validator/consensus/payout stack:

- `qbittensor/challenges/breaking_btc.py` — pure-Python secp256k1 (point add / scalar mult), `Problem/Solution/Verif`, `generate()`/`verify()`, shared `validate_btc_solution()`. **No third-party dependency** on the validator side.
- `qbittensor/validator/solution/challenge_inputs/breaking_btc_setup.py` — generates a key in `[1,2ⁿ)`, writes `challenge_input.json` (mounted) + `verif.json` (hidden).
- `qbittensor/validator/solution/solution_validations/breaking_btc_solution.py` — loads both, calls the shared validator.
- Registered `BREAKING_BTC_CHALLENGE_ID` in `milestones.py`.
- Workbench generator, verifier, `test breaking-btc` command, schema branch, direct-mode entry.
- **Reference solver** (`example_solution/`) — Pollard's **kangaroo** (interval lambda), the same method that solves the real puzzles; pure-Python for modest `n`, with a clear GPU-kangaroo (RCKangaroo / JeanLucPons) upgrade path for the frontier.
- Full test suite (constants vs known vectors, determinism, secret non-leakage, positive/negative/hostile verification, end-to-end kangaroo solve).

Verified end-to-end via the workbench (n=24 recovered in ~2 s; kangaroo confirmed correct through n=40).

**Platform:** one new `Challenge` row + `ChallengeMilestone`s with `configuration = {difficulty: n, max_solution_runtime: 14400}`. Zero changes to submission, consensus, review, or payout.

---

## 7. Two things that make it land

- **The RSA ↔ PQC ↔ BTC triptych on one budget.** Three pillars of modern cryptography — factoring, lattices, elliptic curves — measured on the same GPU and the same 4-hour clock. No one has put the world's cryptographic foundations on a single operational yardstick.
- **The quantum story is the sharpest of the three.** Breaking BTC is the crypto that *will* fall to quantum. Every classical result we log is also a marker on the "how much margin is left before Q-day?" timeline — and the venue where a quantum-assisted break, if it ever comes, would first appear in public.

---

## 8. Companion / roadmap

- **Phase 2 — hidden-key variant.** Add the HASH160 pre-image layer (address-only, pubkey not exposed) to mirror the *brute-force* puzzles (#71 frontier), a distinct difficulty axis.
- **Curve family.** Optionally add other deployed curves (P-256/secp256r1, Ed25519) to broaden "Breaking ECC" beyond Bitcoin.
- **Quantum track.** As quantum ECDLP demonstrations grow (Project Eleven's Q-Day prize is at ~15-bit today), a quantum-hardware sub-track becomes natural.

---

## 9. Recommendation

1. **Ship Breaking BTC** as interval ECDLP on secp256k1, difficulty = interval bit-width, ladder BTC-1…BTC-6 + the standing "Satoshi Line."
2. **Lead with the quantum-exposure narrative** — this is the deployed cryptography quantum computers break, securing trillions, with millions of coins already exposed.
3. Reuse Breaking RSA/PQC economics and lifecycle wholesale; the only net-new engineering is one challenge module + reference solver (done).
