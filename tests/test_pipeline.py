from types import SimpleNamespace

import pytest

from pipeline import daily


@pytest.mark.parametrize(
    ("codes", "expected", "ran"),
    [([0, 0, 0], 0, 3), ([1], 1, 1), ([0, 2], 2, 2)],
)
def test_stops_at_the_first_failure(monkeypatch, codes, expected, ran):
    calls = []

    def fake_run(command, check):
        calls.append(command[2])
        return SimpleNamespace(returncode=codes[len(calls) - 1])

    monkeypatch.setattr(daily.subprocess, "run", fake_run)
    assert daily.run(daily.STEPS) == expected
    order = ["importer.backfill", "importer.timetable", "model.predict"]
    assert calls == order[:ran]
