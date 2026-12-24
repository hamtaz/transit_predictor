import base64
import csv
import gzip
import hashlib
import io
import logging
from contextlib import nullcontext
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from test_importer import ROW

from importer import backfill
from importer.backfill import RemoteFile, discover, download, in_range, parse_name, run

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(backfill.time, "sleep", lambda _: None)


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def ok(content):
    return httpx.Response(200, stream=httpx.ByteStream(content))


def remote(content, period="2026-12-14", shard="000000000000"):
    kind = "daily" if len(period) == 10 else "monthly"
    md5 = base64.b64encode(hashlib.md5(content).digest()).decode()
    return RemoteFile(kind, period, "AKT", shard, len(content), md5)


def csv_gz(*rows):
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=list(ROW))
    writer.writeheader()
    writer.writerows(rows)
    return gzip.compress(out.getvalue().encode())


def test_discover_follows_pages_and_sorts_monthly_before_daily():
    requests = []

    def handler(request):
        requests.append(request)
        page = 2 if "pageToken" in request.url.params else 1
        return httpx.Response(
            200, content=(FIXTURES / f"gcs_listing_page{page}.json").read_bytes()
        )

    files = discover(client(handler), "AKT")
    assert len(requests) == 2
    assert [(f.kind, f.period, f.shard) for f in files] == [
        ("monthly", "2020-01", "000000000000"),
        ("monthly", "2020-02", "000000000000"),
        ("monthly", "2020-02", "000000000001"),
        ("monthly", "2020-02", "000000000002"),
        ("monthly", "2020-02", "000000000003"),
        ("daily", "2026-12-15", "000000000000"),
        ("daily", "2026-12-16", "000000000000"),
    ]
    assert files[0].size == 2851993
    assert files[0].md5 == "qeIJH1Pteh/SqD9gfg0cnw=="


def test_paths():
    name = "siri-et/monthly/2020-02/AKT/000000000001.csv.gz"
    file = parse_name(name, 5, "abc=")
    assert file == RemoteFile("monthly", "2020-02", "AKT", "000000000001", 5, "abc=")
    assert (
        file.url == f"https://storage.googleapis.com/siri_et_files_data-entur-no/{name}"
    )
    assert file.path(Path("raw")) == Path("raw/monthly/2020-02/AKT/000000000001.csv.gz")


def test_unexpected_object_name_is_rejected():
    with pytest.raises(ValueError):
        parse_name("siri-et/daily/../AKT/000000000000.csv.gz", 1, "")


@pytest.mark.parametrize(
    ("period", "start", "end", "expected"),
    [
        ("2026-10", None, None, True),
        ("2026-10", date(2026, 10, 31), None, True),
        ("2026-10", date(2026, 11, 1), None, False),
        ("2026-10", None, date(2026, 10, 1), True),
        ("2026-10", None, date(2026, 9, 30), False),
        ("2026-12-15", date(2026, 12, 15), date(2026, 12, 15), True),
        ("2026-12-15", date(2026, 12, 16), None, False),
        ("2026-12-15", None, date(2026, 12, 14), False),
    ],
)
def test_in_range_keeps_overlapping_periods(period, start, end, expected):
    assert in_range(remote(b"", period), start, end) is expected


def test_download_skips_only_files_with_same_md5(tmp_path):
    requests = []

    def handler(request):
        requests.append(request)
        return ok(b"content")

    file = remote(b"content")
    with client(handler) as http:
        path = download(http, file, tmp_path)
        assert path.read_bytes() == b"content"
        download(http, file, tmp_path)
        assert len(requests) == 1

        path.write_bytes(b"CONTENT")  # same size
        download(http, file, tmp_path)
        assert len(requests) == 2
        assert path.read_bytes() == b"content"


def test_download_retries_server_errors_but_not_missing_files(tmp_path):
    statuses = iter([503, 200, 404])
    with client(
        lambda _: httpx.Response(next(statuses), stream=httpx.ByteStream(b"x"))
    ) as http:
        assert download(http, remote(b"x"), tmp_path).read_bytes() == b"x"
        with pytest.raises(httpx.HTTPStatusError):
            download(http, remote(b"x", "2026-12-15"), tmp_path)
    assert next(statuses, None) is None


def test_download_rejects_wrong_md5(tmp_path):
    file = remote(b"expected")
    with client(lambda _: ok(b"EXPECTED")) as http, pytest.raises(ValueError):
        download(http, file, tmp_path)
    assert not file.path(tmp_path).exists()


def test_days_selects_only_daily_files_in_the_window(monkeypatch):
    today = date.today()
    days = {n: (today - timedelta(days=n)).isoformat() for n in (1, 3, 4)}
    files = [
        remote(b"", today.isoformat()[:7]),
        *(remote(b"", d) for d in days.values()),
    ]
    selected = []
    monkeypatch.setenv("ET_CLIENT_NAME", "test")
    monkeypatch.setattr(backfill, "discover", lambda *_: files)
    monkeypatch.setattr(backfill, "dry_run", lambda files, _: selected.extend(files))
    monkeypatch.setattr(
        "sys.argv", ["backfill", "--datasource", "AKT", "--days", "3", "--dry-run"]
    )
    backfill.main()
    assert [f.period for f in selected] == [days[1], days[3]]


@pytest.mark.parametrize(
    "extra", [["--from", "2026-12-01"], ["--to", "2026-12-01"], ["--days", "0"]]
)
def test_days_rejects_invalid_combinations(monkeypatch, capsys, extra):
    monkeypatch.setattr(
        "sys.argv", ["backfill", "--datasource", "AKT", "--days", "3", *extra]
    )
    with pytest.raises(SystemExit) as e:
        backfill.main()
    assert e.value.code == 2
    assert "--days" in capsys.readouterr().err.splitlines()[-1]


def test_run_continues_after_failed_files(conn, tmp_path, caplog):
    first = csv_gz(ROW)
    # Fails on its second row, after the first was copied.
    broken = csv_gz(ROW | {"sequenceNr": "8"}, ROW | {"sequenceNr": "x"})
    last = csv_gz(ROW | {"operatingDate": "2026-12-17"})
    contents = {"2026-12-14": first, "2026-12-15": broken, "2026-12-17": last}
    files = [remote(content, period) for period, content in contents.items()]
    files.insert(2, remote(b"missing", "2026-12-16"))

    def handler(request):
        period = request.url.path.split("/")[4]
        if period not in contents:
            return httpx.Response(404)
        return ok(contents[period])

    caplog.set_level(logging.INFO, "importer")
    with client(handler) as http:
        failed = run(http, files, tmp_path, lambda: nullcontext(conn))

    assert failed == 2
    stored = conn.execute(
        "SELECT service_date, stop_sequence FROM stop_calls ORDER BY 1"
    ).fetchall()
    assert stored == [(date(2026, 12, 14), 2), (date(2026, 12, 17), 2)]
    summary = caplog.messages[-1]
    assert "ok=2 failed=2 inserted=2 updated=0 qa1b=2/2" in summary
    assert "service_date=2026-12-14..2026-12-17" in summary
