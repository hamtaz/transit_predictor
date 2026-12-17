import argparse
import logging
import os
import time
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from importer.db import import_file

log = logging.getLogger("importer")


def main():
    parser = argparse.ArgumentParser(prog="importer")
    parser.add_argument(
        "files", nargs="+", type=Path, metavar="file", help=".csv or .csv.gz"
    )
    files = parser.parse_args().files
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        for path in files:
            start = time.monotonic()
            r = import_file(conn, path)
            log.info(
                "file=%s read=%d inserted=%d updated=%d qa1b=%d/%d (%s) duration=%.2fs",
                path,
                r.read,
                r.inserted,
                r.updated,
                r.matched,
                r.measured,
                f"{r.matched / r.measured:.2%}" if r.measured else "n/a",
                time.monotonic() - start,
            )


if __name__ == "__main__":
    main()
