"""Import history and timetable, predict, and delete old rows.

A failed step does not stop the next ones: old input gives better predictions than none.
"""

import logging
import subprocess
import sys

STEPS = [
    ["importer.backfill", "--datasource", "AKT", "--days", "30"],
    ["importer.timetable", "--days", "7"],
    ["model.predict", "--days", "7"],
    ["pipeline.cleanup"],
]

log = logging.getLogger("pipeline.daily")


def run(steps):
    """Run each module in its own process; return 1 if any of them failed, else 0."""
    failed = []
    for step in steps:
        log.info("start: %s", " ".join(step))
        code = subprocess.run([sys.executable, "-m", *step], check=False).returncode
        if code:
            log.error("%s failed with exit code %d, continuing", step[0], code)
            failed.append(step[0])
    if failed:
        log.error("done, but these steps failed: %s", ", ".join(failed))
        return 1
    log.info("done")
    return 0


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    sys.exit(run(STEPS))


if __name__ == "__main__":
    main()
