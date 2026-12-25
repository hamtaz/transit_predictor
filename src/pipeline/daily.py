"""Import history and timetable, then predict; stop at the first failure."""

import logging
import subprocess
import sys

STEPS = [
    ["importer.backfill", "--datasource", "AKT", "--days", "30"],
    ["importer.timetable", "--days", "7"],
    ["model.predict", "--days", "7"],
]

log = logging.getLogger("pipeline.daily")


def run(steps):
    """Run each module in its own process; return the first non-zero exit code, or 0."""
    for step in steps:
        log.info("start: %s", " ".join(step))
        code = subprocess.run([sys.executable, "-m", *step], check=False).returncode
        if code:
            log.error("stopped: %s failed with exit code %d", step[0], code)
            return code
    log.info("done")
    return 0


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    sys.exit(run(STEPS))


if __name__ == "__main__":
    main()
