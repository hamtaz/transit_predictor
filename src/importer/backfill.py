import argparse
import base64
import hashlib
import logging
import os
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from typing import NamedTuple

import httpx
import psycopg
from dotenv import load_dotenv

from importer.db import import_file

BUCKET = "siri_et_files_data-entur-no"
LIST_URL = f"https://storage.googleapis.com/storage/v1/b/{BUCKET}/o"
NAME = re.compile(
    r"siri-et/(?:(daily)/(\d{4}-\d\d-\d\d)|(monthly)/(\d{4}-\d\d))/(\w+)/(\d+)\.csv\.gz"
)
RETRY_DELAYS = (1, 5, 20)

log = logging.getLogger("importer.backfill")


def md5(path):
    """Base64 MD5, as in the GCS listing."""
    with path.open("rb") as f:
        return base64.b64encode(hashlib.file_digest(f, "md5").digest()).decode()


class RemoteFile(NamedTuple):
    kind: str
    period: str
    datasource: str
    shard: str
    size: int
    md5: str

    @property
    def key(self):
        return f"{self.kind}/{self.period}/{self.datasource}/{self.shard}.csv.gz"

    @property
    def url(self):
        return f"https://storage.googleapis.com/{BUCKET}/siri-et/{self.key}"

    def path(self, raw_dir):
        return raw_dir / self.key

    def is_downloaded(self, raw_dir):
        path = self.path(raw_dir)
        return path.exists() and md5(path) == self.md5


def parse_name(name, size, md5_hash):
    match = NAME.fullmatch(name)
    if not match:
        raise ValueError(f"unexpected object name {name!r}")
    kind, period, datasource, shard = filter(None, match.groups())
    return RemoteFile(kind, period, datasource, shard, size, md5_hash)


def retry(call):
    for delay in (*RETRY_DELAYS, None):
        try:
            return call()
        except httpx.HTTPError as e:
            status = (
                e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None
            )
            permanent = status is not None and status < 500 and status != 429
            if permanent or delay is None:
                raise
            log.warning("%s: %s, retrying in %ds", type(e).__name__, e, delay)
            time.sleep(delay)


def discover(client, datasource):
    """List all daily and monthly files in the bucket, monthly first, oldest first."""
    params = {
        "prefix": "siri-et/",
        "matchGlob": f"siri-et/*/*/{datasource}/*.csv.gz",
        "fields": "nextPageToken,items(name,size,md5Hash)",
    }

    def get_page():
        return client.get(LIST_URL, params=params).raise_for_status().json()

    files = []
    while True:
        page = retry(get_page)
        files += [
            parse_name(i["name"], int(i["size"]), i["md5Hash"])
            for i in page.get("items", [])
        ]
        if "nextPageToken" not in page:
            return sorted(files, key=lambda f: (f.kind != "monthly", f.period, f.shard))
        params["pageToken"] = page["nextPageToken"]


def in_range(file, start, end):
    """True if any day of the file's period is within start..end (both inclusive)."""
    n = len(file.period)
    return (start is None or file.period >= start.isoformat()[:n]) and (
        end is None or file.period <= end.isoformat()[:n]
    )


def download(client, file, raw_dir):
    path = file.path(raw_dir)
    if file.is_downloaded(raw_dir):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")

    def fetch():
        with client.stream("GET", file.url) as response, part.open("wb") as f:
            response.raise_for_status()
            for chunk in response.iter_raw():
                f.write(chunk)

    retry(fetch)
    if (actual := md5(part)) != file.md5:
        raise ValueError(f"expected MD5 {file.md5}, got {actual}")
    part.replace(path)
    return path


def run(client, files, raw_dir, connect):
    """Download and import each file in its own transaction; return the number of failures."""
    results = []
    failed = []
    for n, file in enumerate(files, 1):
        start = time.monotonic()
        try:
            path = download(client, file, raw_dir)
            with connect() as conn:
                result = import_file(conn, path)
        except Exception as e:  # noqa: BLE001 - one bad file must not stop the backfill
            failed.append(file.key)
            log.error(
                "[%d/%d] file=%s failed: %s: %s",
                n,
                len(files),
                file.key,
                type(e).__name__,
                e,
            )
            continue
        results.append(result)
        log.info(
            "[%d/%d] file=%s %s duration=%.2fs",
            n,
            len(files),
            file.key,
            result,
            time.monotonic() - start,
        )
    for key in failed:
        log.error("failed: %s", key)
    log.info(
        "summary: ok=%d failed=%d inserted=%d updated=%d qa1b=%d/%d service_date=%s..%s",
        len(results),
        len(failed),
        sum(r.inserted for r in results),
        sum(r.updated for r in results),
        sum(r.matched for r in results),
        sum(r.measured for r in results),
        min((r.first_date for r in results if r.first_date), default=None),
        max((r.last_date for r in results if r.last_date), default=None),
    )
    return len(failed)


def dry_run(files, raw_dir):
    for file in files:
        action = "skip download" if file.is_downloaded(raw_dir) else "download"
        log.info("%s (%.1f MB): %s, import", file.key, file.size / 1e6, action)
    for kind in ("monthly", "daily"):
        group = [f for f in files if f.kind == kind]
        if group:
            log.info(
                "%s: %d files, %d periods (%s..%s), %.1f MB",
                kind,
                len(group),
                len({f.period for f in group}),
                group[0].period,
                group[-1].period,
                sum(f.size for f in group) / 1e6,
            )
    missing = [f for f in files if not f.is_downloaded(raw_dir)]
    log.info(
        "dry run: would download %d files (%.1f MB) and import %d files",
        len(missing),
        sum(f.size for f in missing) / 1e6,
        len(files),
    )


def main():
    parser = argparse.ArgumentParser(
        prog="importer.backfill",
        description="Download and import Entur's SIRI-ET history. Files are imported whole:"
        " a monthly file is included if any of its days is in the range.",
    )
    parser.add_argument("--datasource", required=True)
    parser.add_argument(
        "--from", dest="start", type=date.fromisoformat, metavar="YYYY-MM-DD"
    )
    parser.add_argument(
        "--to", dest="end", type=date.fromisoformat, metavar="YYYY-MM-DD"
    )
    parser.add_argument(
        "--days", type=int, metavar="N", help="only the daily files for the last N days"
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not args.datasource.isalnum():
        parser.error("--datasource must be alphanumeric")
    if args.start and args.end and args.start > args.end:
        parser.error("--from is after --to")
    if args.days is not None:
        if args.start or args.end:
            parser.error("--days can't be combined with --from/--to")
        if args.days < 1:
            parser.error("--days must be at least 1")
        args.start = date.today() - timedelta(days=args.days)

    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    raw_dir = Path(os.environ.get("RAW_DIR", "data/raw"))
    headers = {"ET-Client-Name": os.environ["ET_CLIENT_NAME"]}
    with httpx.Client(headers=headers, timeout=60) as client:
        files = [
            f
            for f in discover(client, args.datasource)
            if in_range(f, args.start, args.end)
            and (args.days is None or f.kind == "daily")
        ]
        if not files:
            sys.exit("no files found")
        if args.dry_run:
            dry_run(files, raw_dir)
            return
        url = os.environ["DATABASE_URL"]
        failed = run(
            client, files, raw_dir, lambda: psycopg.connect(url, autocommit=True)
        )
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
