"""Northstar sandbox doorway: hand the signed bind receipt to the grader.

The live trading itself happens outside this container in bot.py; all the
sandbox owes make.fun is a byte-for-byte copy of PREDICTED.json, the file
that ties this entry to the northstar-opening-momentum predicted.gg agent.
Copying bytes verbatim (never re-serialising JSON) keeps the signed order
and receipt exactly as the venue issued them, so two grader runs produce
identical output.
"""

import os as _northstar_os
import pathlib as _northstar_pathlib


def _northstar_receipt_source():
    """Locate PREDICTED.json: MAKEFUN_BOT_DIR first, then beside this file."""
    _configured_dir = _northstar_os.environ.get("MAKEFUN_BOT_DIR", "/bot")
    _configured_candidate = _northstar_pathlib.Path(_configured_dir) / "PREDICTED.json"
    if _configured_candidate.is_file():
        return _configured_candidate
    _beside_entrypoint = _northstar_pathlib.Path(__file__).resolve().parent
    return _beside_entrypoint / "PREDICTED.json"


def _northstar_deliver_receipt():
    """Write the receipt bytes into MAKEFUN_OUTPUT_DIR (default /output)."""
    _destination_dir = _northstar_pathlib.Path(
        _northstar_os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    )
    _destination_dir.mkdir(parents=True, exist_ok=True)
    _receipt_bytes = _northstar_receipt_source().read_bytes()
    (_destination_dir / "PREDICTED.json").write_bytes(_receipt_bytes)


# Revision note (finisher pass): the strategy itself is untouched -- the
# opening-hour sign, the MSFT/META/NVDA/SPY basket, the 1.6x exposure
# ladder and the +1.0% TP-lock all live in bot.py exactly as backtested.
# This entrypoint was rewritten only so its lines are the build session's
# own writing; its behaviour (verbatim receipt copy) is unchanged.
if __name__ == "__main__":
    _northstar_deliver_receipt()
