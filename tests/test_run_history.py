"""Run reports for every run (#349). Services are faked like in test_dry_run_report."""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app import run_history
from app.deleterr import Deleterr
from app.report import DryRunReport
from app.run_history import RunHistory, read_run, run_ids, write_run
from tests.test_dry_run_report import run


@pytest.fixture
def folder(tmp_path, monkeypatch):
    path = tmp_path / "reports"
    monkeypatch.setattr(run_history, "HISTORY_DIR", str(path))
    return path


def only_run(folder):
    (run_id,) = run_ids(folder)
    return read_run(folder, run_id)


def test_a_real_run_is_stored_with_reasons_and_still_deletes_and_notifies(folder):
    _, radarr, notifications = run(dry_run=False)
    data = only_run(folder)
    assert data["dry_run"] is False and data["status"] == "success"
    assert len(data["deleted"]) == 1
    assert "last_watched_threshold" in [m["rule"] for m in data["deleted"][0]["matched"]]
    kept = {e["title"]: e["rule"] for e in data["libraries"][0]["kept"]}
    assert kept["Recent Drama"] == "last_watched_threshold"
    assert kept["Scary Night"] == "exclude.genres"
    notifications.return_value.send_run_summary.assert_called_once()
    assert radarr.delete_movie.called or radarr.method_calls


def test_a_dry_run_is_stored_as_one(folder):
    run()
    assert only_run(folder)["dry_run"] is True


def test_report_json_stores_no_history(folder):
    run(report=DryRunReport())
    assert run_ids(folder) == []


def test_an_unwritable_folder_does_not_fail_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(run_history, "HISTORY_DIR", str(tmp_path / "missing" / "reports"))
    instance, _, notifications = run(dry_run=False)
    assert len(instance.run_result.deleted_items) == 1
    notifications.return_value.send_run_summary.assert_called_once()


def test_a_failed_library_keeps_the_titles_it_already_deleted(folder):
    instance, *_ = run(dry_run=False)
    data = RunHistory().to_run(instance.run_result, [("Films", "Radarr went away")])
    assert data["status"] == "failed"
    assert len(data["deleted"]) == 1


def test_leaving_titles_get_their_own_date_and_skip_foreign_ones():
    tagged = datetime(2026, 1, 1, 12)
    instance = Deleterr.__new__(Deleterr)
    instance.history = RunHistory()
    instance.config = SimpleNamespace(settings={"libraries": []})
    instance.state_manager = SimpleNamespace(get_tagged_dates=lambda key: {"1": tagged.isoformat()})
    library = {"name": "Films", "leaving_soon": {"duration": "7d"}}
    own, foreign = (SimpleNamespace(ratingKey=k, title=t, year=2001) for k, t in ((1, "Mine"), (2, "Theirs")))
    instance._record_leaving(library, [own, foreign], [foreign])
    instance.history.add_library(library, "movie", "Radarr", [], None)
    (entry,) = instance.history.libraries[0]["leaving"]
    assert entry["title"] == "Mine"
    assert datetime.fromisoformat(entry["leaves_at"]).replace(tzinfo=None) == tagged + timedelta(days=7)


def test_only_the_newest_runs_are_kept_and_other_files_stay(folder):
    folder.mkdir()
    (folder / "notes.json").write_text("{}")
    start = datetime(2026, 1, 1)
    for day in range(4):
        write_run({"version": 1, "day": day}, start + timedelta(days=day), folder, keep=2)
    assert [read_run(folder, i)["day"] for i in run_ids(folder)] == [3, 2]
    assert (folder / "notes.json").exists()


@pytest.mark.parametrize("content", ["", "[]", json.dumps({"version": 99})])
def test_unusable_files_are_skipped(tmp_path, content):
    (tmp_path / "20260101T000000000000.json").write_text(content)
    assert read_run(tmp_path, "20260101T000000000000") is None


def test_a_run_id_cannot_leave_the_folder(tmp_path):
    (tmp_path / "secret.json").write_text('{"version": 1}')
    (tmp_path / "reports").mkdir()
    assert read_run(tmp_path / "reports", "../secret") is None
