"""Fit the score calibration from accumulated user feedback.

    python -m jobs.fit_calibration          # fit and save if it beats identity
    python -m jobs.fit_calibration --dry-run

Reports "not yet" as a normal outcome. Until the feedback table has enough
rated sessions, scoring runs uncalibrated and that is the correct behaviour.
"""
from __future__ import annotations

import argparse
import json
import sys

from logging_config import configure_logging


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="evaluate the fit but do not write the model",
    )
    args = parser.parse_args()

    configure_logging()

    from db import init_db
    from ml.calibration import fit_calibration

    init_db()
    result = fit_calibration(save=not args.dry_run)
    print(json.dumps(result, indent=2))

    # Not having enough data yet is not a failure; a rejected fit is not
    # either. Only a genuine error should make a scheduler shout.
    return 0


if __name__ == "__main__":
    sys.exit(main())
