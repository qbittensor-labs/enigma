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
Challenge interface for Breaking BTC (interval ECDLP on secp256k1).

Bitcoin's security rests on the Elliptic-Curve Discrete-Logarithm Problem
(ECDLP): given the base point G and a public key Q = k·G on Bitcoin's own curve
secp256k1, recovering the private key k is believed infeasible. This challenge
attacks a *scaled-down* version of exactly that problem, scaled along its single
security-determining knob — the size of the private key.

An instance is:

    Given the public key Q = k·G on secp256k1, where the private key k is known
    to lie in the interval [1, 2^n), recover k.

This mirrors the real-world "Bitcoin puzzle" transactions, whose private keys
are drawn from bounded intervals and whose public keys were published, turning a
2^n brute force into a 2^(n/2) interval attack (Pollard's kangaroo). Difficulty
is the interval bit-width n; the curve is always Bitcoin's real secp256k1.

Verification is a single elliptic-curve scalar multiplication (check k·G == Q and
1 <= k < 2^n) — as unambiguous as checking p·q == N for RSA.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import logging
from typing import *

from . import Challenge, Serde

_logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# secp256k1 domain parameters (SEC 2 v2, §2.4.1) — Bitcoin's curve.
#   y^2 = x^3 + 7  over F_p,   cofactor 1, order N is prime.
# ---------------------------------------------------------------------------
SECP256K1_P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
SECP256K1_A = 0
SECP256K1_B = 7
SECP256K1_GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
SECP256K1_GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
SECP256K1_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141

_DOMAIN_K = b"ENIGMA-BTC-privkey"

# A curve point in affine coordinates, or ``None`` for the point at infinity.
Point = Optional[Tuple[int, int]]


def is_on_curve(pt: Point) -> bool:
    """Return True if ``pt`` satisfies y^2 = x^3 + 7 (mod p), or is infinity."""
    if pt is None:
        return True
    x, y = pt
    return (y * y - (x * x * x + SECP256K1_B)) % SECP256K1_P == 0


def point_add(p1: Point, p2: Point) -> Point:
    """Add two secp256k1 points (affine, a=0)."""
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    P = SECP256K1_P
    if x1 == x2 and (y1 + y2) % P == 0:
        return None  # P + (-P) = O
    if x1 == x2 and y1 == y2:
        # doubling: lambda = 3x^2 / 2y
        lam = (3 * x1 * x1) * pow(2 * y1 % P, P - 2, P) % P
    else:
        lam = (y2 - y1) * pow((x2 - x1) % P, P - 2, P) % P
    x3 = (lam * lam - x1 - x2) % P
    y3 = (lam * (x1 - x3) - y1) % P
    return (x3, y3)


def scalar_mult(k: int, pt: Point) -> Point:
    """Compute k·pt on secp256k1 via double-and-add (k reduced mod the order)."""
    k %= SECP256K1_N
    if k == 0 or pt is None:
        return None
    result: Point = None
    addend: Point = pt
    while k:
        if k & 1:
            result = point_add(result, addend)
        addend = point_add(addend, addend)
        k >>= 1
    return result


G: Point = (SECP256K1_GX, SECP256K1_GY)


def interval_bound(n_bits: int) -> int:
    """Exclusive upper bound on the private key for interval bit-width ``n_bits``.

    Private keys are drawn from ``[1, 2**n_bits)``, but a real secp256k1 private
    key cannot reach or exceed the group order ``N`` (``N < 2**256``), so the
    bound is capped at ``N``. For every funded milestone (``n_bits <= 255``) this
    is just ``2**n_bits``; only the full-width "Satoshi Line" (``n_bits == 256``)
    is clamped to ``N``.

    This cap is what makes the discrete log *unique* in the interval: with the
    bound at ``N`` the interval is always a subset of ``[1, N)``, so at most one
    ``k`` generates ``Q`` — exactly as for real Bitcoin keys, which live in
    ``[1, N)``, never in ``[1, 2**256)``. Without it, at ``n_bits == 256`` the
    interval width exceeds ``N`` and a key could have two representatives
    (``k`` and ``k + N``), breaking both uniqueness and the exact-match check.
    """
    return min(1 << n_bits, SECP256K1_N)


def public_key(k: int) -> Point:
    """Return the secp256k1 public key Q = k·G for private key k."""
    return scalar_mult(k, G)


@dataclass
class Problem(Serde):
    """
    Dataclass to hold problem instances of the `BreakingBTC` challenge.

    Attributes:
        difficulty (`int`):
            The difficulty level (equal to the interval bit-width `n`).
        n_bits (`int`):
            The private key `k` is known to satisfy `1 <= k < 2**n_bits`. This is
            the quantity that sets the hardness; a Pollard-kangaroo attack costs
            about `2**(n_bits/2)` elliptic-curve operations.
        curve (`str`):
            The curve name; always `"secp256k1"` (Bitcoin's curve).
        qx (`int`):
            The x-coordinate of the public key `Q = k·G`.
        qy (`int`):
            The y-coordinate of the public key `Q = k·G`.
    """
    difficulty: int
    n_bits: int
    curve: str
    qx: int
    qy: int


@dataclass
class Solution(Serde):
    """
    Dataclass to hold the solution to a `BreakingBTC` problem.

    Attributes:
        status (`str`):
            Final solution status.
        k (`Optional[int]`):
            The recovered private key.
    """
    status: str
    k: Optional[int]


@dataclass
class Verif(Serde):
    """
    Dataclass to hold verification data for a `BreakingBTC` problem.

    Attributes:
        n_bits (`int`):
            Interval bit-width.
        qx, qy (`int`):
            Public-key coordinates.
        k (`int`):
            The planted private key (ground truth).
    """
    n_bits: int
    qx: int
    qy: int
    k: int


def validate_btc_solution(
    solution: Solution, verif: Verif, prob: Problem | None = None, require_success_status: bool = True
) -> tuple[bool, str | None]:
    """Single source of truth for Breaking BTC solution correctness.

    Shared between BreakingBTC.verify (offline workbench) and the live validator
    to prevent divergence. A solution is accepted iff the claimed private key:

      1. is an integer in the declared interval `[1, interval_bound(n_bits))`
         (= `[1, 2**n_bits)`, capped at the group order N); and
      2. actually generates the public key: `k·G == Q`; and
      3. equals the planted key.

    Because the interval is capped at N it is always a subset of `[1, N)`, so
    (1)+(2) alone already pin k down uniquely (G generates a prime-order group,
    the discrete log is unique in `[1, N)`); (3) is belt-and-suspenders that
    makes a false accept impossible. Returns (success, failure_reason or None).
    """
    if require_success_status and getattr(solution, "status", None) != "success":
        return False, f"Solution status is '{getattr(solution, 'status', None)}', not 'success'"

    if solution.k is None:
        return False, "Solution has no private key (k is null)"

    try:
        k = int(solution.k)
    except (TypeError, ValueError):
        return False, "Solution private key is not an integer"

    # (1) range — reject out-of-interval before any curve arithmetic.
    # The bound is min(2**n_bits, N): at n_bits == 256 this excludes k >= N, which
    # keeps the discrete log unique and the planted-key match well-defined.
    ub = interval_bound(verif.n_bits)
    if not (1 <= k < ub):
        return False, f"Private key out of interval: k must satisfy 1 <= k < min(2**{verif.n_bits}, N)"

    # (2) k actually generates the public key
    Q = (verif.qx, verif.qy)
    if not is_on_curve(Q):
        return False, "Public key is not a valid secp256k1 point"
    if public_key(k) != Q:
        return False, "k·G != Q: private key does not generate the public key"

    # (3) match the planted key (defense in depth)
    if k != int(verif.k):
        return False, "Recovered key does not match the planted key"

    if prob is not None:
        if prob.qx != verif.qx or prob.qy != verif.qy or prob.n_bits != verif.n_bits:
            return False, "Problem/Verif parameter mismatch"

    return True, None


@dataclass
class BreakingBTC(Challenge[Problem, Solution, Verif]):
    """
    The Breaking BTC challenge (interval ECDLP on secp256k1).

    Attributes:
        difficulty (`int`):
            The difficulty level, equal to the interval bit-width `n_bits`.
        n_bits (`int`):
            The private key is drawn from `[1, 2**n_bits)`.
    """
    difficulty: int
    n_bits: int

    def generate(self, seed: int) -> tuple[Problem, Verif]:
        n = self.n_bits
        if not (1 <= n <= 256):
            raise ValueError(f"n_bits must be in [1, 256], got {n}")

        master = int(seed) % (1 << 256)
        # Derive k deterministically and uniformly in [1, interval_bound(n)).
        # For n <= 255 the bound is 2**n (unchanged); at n == 256 it is the group
        # order N, so the key is a valid secp256k1 private key in [1, N).
        ub = interval_bound(n)
        raw = hashlib.shake_256(master.to_bytes(32, "big") + _DOMAIN_K).digest(64)
        k = 1 + (int.from_bytes(raw, "big") % (ub - 1))

        Q = public_key(k)
        if Q is None:  # astronomically unlikely (k ≡ 0 mod order)
            raise RuntimeError("degenerate key (k ≡ 0 mod order); reseed")
        qx, qy = Q

        _logger.info(f"Generated secp256k1 ECDLP instance: interval bit-width n={n}")
        problem = Problem(difficulty=self.difficulty, n_bits=n, curve="secp256k1", qx=qx, qy=qy)
        verif = Verif(n_bits=n, qx=qx, qy=qy, k=k)
        return (problem, verif)

    def verify(self, prob: Problem, sol: Solution, verif: Verif) -> bool:
        success, reason = validate_btc_solution(
            sol, verif, prob, require_success_status=False
        )
        if success:
            _logger.info("Verification SUCCESS")
        else:
            _logger.info(f"Verification FAILURE: {reason or 'key does not match'}")
        return success
