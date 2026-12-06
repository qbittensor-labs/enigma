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
Challenge setup for Breaking BTC (interval ECDLP on secp256k1).

Generates a random private key in [1, 2^n) where n is the milestone's
``configuration.difficulty``, computes the public key on secp256k1, and writes
the challenge input (for the miner container) and the verification data (for the
validator's post-run check).

Files written:
    challenge_input.json  — JSON {difficulty, n_bits, curve, qx, qy} read by the miner
    verif.json            — JSON {n_bits, qx, qy, k} used by the validator
"""

import json
import os
import secrets

import bittensor as bt

from qbittensor.challenges.breaking_btc import BreakingBTC


def breaking_btc_setup(
    absolute_output_folder_location: str,
    configuration: dict | None = None,
    platform_client: "object | None" = None,
    milestone_id: str | None = None,
    challenge_id: str | None = None,
    submission_id: str | None = None,
) -> str:
    """Generate a Breaking BTC challenge and write it to the mount directory.

    Reads ``difficulty`` (the interval bit-width n) from the milestone
    configuration. Raises if difficulty is missing.

    ``submission_id`` is accepted because the validator passes it to every
    setup handler. The instance is drawn from a fresh CSPRNG seed and does
    not depend on it.
    """
    config = configuration or {}
    difficulty = config.get("difficulty")

    if difficulty is None:
        bt.logging.critical(
            "❌ Breaking BTC setup failed: 'difficulty' missing from milestone configuration. "
            "Cannot generate an ECDLP instance without a known interval bit-width. "
            f"Configuration received: {config}"
        )
        raise RuntimeError(
            "Breaking BTC setup requires 'difficulty' (the interval bit-width n) in milestone "
            "configuration, but none was provided. Check that the platform API is returning "
            "configuration for this milestone."
        )

    n = int(difficulty)
    seed = secrets.randbits(256)

    # A Pollard-kangaroo attack costs ~2^(n/2) EC operations. Warn when that is
    # small enough to be trivially solvable, so a test-scale instance is not
    # accidentally deployed as a funded prize milestone.
    if n < 64:
        bt.logging.warning(
            f"⚠️ Breaking BTC interval bit-width n={n} implies only ~2^{n // 2} kangaroo "
            "operations. This is fine for testing but must NOT be used as a funded prize "
            "milestone (use n>=64, and n>=90 to be near the single-GPU frontier)."
        )

    bt.logging.info(f"₿ Generating secp256k1 ECDLP instance (interval bit-width n={n})...")
    challenge = BreakingBTC(difficulty=n, n_bits=n)
    problem, verif_data = challenge.generate(seed)
    bt.logging.info(f"₿ Generated secp256k1 public key for a private key in [1, 2^{n})")

    # Challenge input for the miner container
    challenge_path = f"{absolute_output_folder_location}/challenge_input.json"
    with open(challenge_path, "w") as f:
        json.dump(problem.to_dict(), f)

    # Verification data — written to the PARENT of the mount directory so it is
    # NOT visible inside the miner container.
    workspace_dir = os.path.dirname(absolute_output_folder_location)
    verif = verif_data.to_dict()
    verif["difficulty"] = n
    verif_path = os.path.join(workspace_dir, "verif.json")
    with open(verif_path, "w") as f:
        json.dump(verif, f)

    bt.logging.info(f"₿ Challenge input written to {challenge_path}")
    return challenge_path
