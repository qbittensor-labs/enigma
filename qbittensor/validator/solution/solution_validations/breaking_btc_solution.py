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
Validation for Breaking BTC solutions.

Reads the miner's result.json, loads the instance parameters and planted private
key from verif.json (written during setup), and checks that the recovered key is
in the declared interval and generates the public key (k·G == Q).
"""

import json
import os

import bittensor as bt

from qbittensor.challenges.breaking_btc import (
    Solution,
    Verif,
    validate_btc_solution,
)
from qbittensor.challenges.solution_output import RESULT_JSON_FILENAME
from qbittensor.validator.solution.constants import (
    CONTAINER_OUTPUT_DIRNAME,
    CONTAINER_SOLUTION_DIRNAME,
)
from qbittensor.validator.solution.run_solution import resolve_verif_json


def _find_result_json(solution_folder_path: str) -> str | None:
    """Locate result.json in the solution output directory."""
    candidates = [
        os.path.join(solution_folder_path, CONTAINER_OUTPUT_DIRNAME, CONTAINER_SOLUTION_DIRNAME, RESULT_JSON_FILENAME),
        os.path.join(solution_folder_path, CONTAINER_OUTPUT_DIRNAME, RESULT_JSON_FILENAME),
        os.path.join(solution_folder_path, RESULT_JSON_FILENAME),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def run(solution_folder_path: str) -> tuple[bool, str | None]:
    """
    Validate a Breaking BTC solution by checking the submitted private key.

    Returns (success, failure_reason).
    """
    verif_path = resolve_verif_json(solution_folder_path)
    if not verif_path:
        msg = "verif.json not found — cannot verify Breaking BTC solution"
        bt.logging.error(f"❌ {msg}")
        return False, msg

    try:
        with open(verif_path, "r") as f:
            verif = json.load(f)
    except Exception as e:
        msg = f"Failed to read verif.json: {e}"
        bt.logging.error(f"❌ {msg}")
        return False, msg

    result_path = _find_result_json(solution_folder_path)
    if not result_path:
        msg = f"{RESULT_JSON_FILENAME} not found in solution output"
        bt.logging.error(f"❌ {msg}")
        return False, msg

    try:
        with open(result_path, "r") as f:
            solution = json.load(f)
    except Exception as e:
        msg = f"Failed to read {RESULT_JSON_FILENAME}: {e}"
        bt.logging.error(f"❌ {msg}")
        return False, msg

    try:
        verif_obj = Verif(
            n_bits=verif["n_bits"],
            qx=verif["qx"],
            qy=verif["qy"],
            k=verif["k"],
        )
        sol_obj = Solution(
            status=solution.get("status"),
            k=solution.get("k"),
        )
        ok, reason = validate_btc_solution(
            sol_obj, verif_obj, prob=None, require_success_status=True
        )
    except Exception as e:
        msg = f"Failed to validate solution: {e}"
        bt.logging.error(f"❌ {msg}")
        return False, msg

    if not ok:
        bt.logging.error(f"❌ {reason}")
        return False, reason

    bt.logging.info(
        f"✅ Breaking BTC solution verified: private key in [1, 2^{verif.get('n_bits', '?')}) "
        f"recovered on secp256k1"
    )
    return True, None
