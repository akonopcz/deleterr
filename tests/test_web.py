"""The read-only web view, over real HTTP."""

import threading
from datetime import date, datetime
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from app.run_history import run_ids, write_run
from app.web import departures, make_server
from scripts.demo_reports import write_demo


@pytest.fixture
def site(tmp_path):
    with make_server(tmp_path, port=0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield tmp_path, f"http://127.0.0.1:{server.server_port}"
        server.shutdown()


def get(url):
    with urlopen(url, timeout=5) as response:
        return response.read().decode()


def status_of(request):
    with pytest.raises(HTTPError) as error:
        urlopen(request, timeout=5)
    return error.value.code


def test_empty_folder_says_so(site):
    assert "No runs yet" in get(site[1] + "/")


def test_overview_links_to_every_run_and_run_pages_render(site):
    folder, url = site
    write_demo(folder)
    overview = get(url + "/")
    assert "Tomorrow" in overview or "Next run" in overview
    for run_id in run_ids(folder):
        assert f"/runs/{run_id}" in overview
        assert "Run of" in get(f"{url}/runs/{run_id}")


def test_an_old_run_counts_days_from_its_own_date(site):
    folder, url = site
    write_demo(folder)
    page = get(f"{url}/runs/{run_ids(folder)[-2]}")
    assert "Tomorrow" in page and "In 7 days" in page


def test_search_narrows_kept_titles(site):
    folder, url = site
    write_demo(folder)
    assert "No kept title matches" in get(f"{url}/runs/{run_ids(folder)[0]}?q=zzz")


def test_titles_are_escaped(site):
    folder, url = site
    entry = {"title": "<script>x</script>", "year": 2001, "leaves_at": None}
    write_run({
        "version": 1, "status": "success", "dry_run": False, "started_at": None, "deleted": [], "moved": [], "failed_libraries": [],
        "libraries": [{"name": "Films", "leaving_soon": True, "leaving": [entry], "next_up": [], "kept": [], "notes": []}],
    }, datetime(2026, 1, 1), folder)
    page = get(url + "/")
    assert "<script>" not in page and "&lt;script&gt;" in page


def test_unknown_paths_and_writes_are_refused(site):
    _, url = site
    assert status_of(url + "/runs/../../etc/passwd") == 404
    assert status_of(Request(url + "/", method="POST")) == 501
    assert status_of(Request(url + "/", method="DELETE")) == 501


def test_departures_are_sorted_by_day_with_undated_last():
    def entry(title, day):
        return {"title": title, "leaves_at": day and f"2026-01-{day}T12:00:00+00:00"}

    library = {"name": "Films", "leaving_soon": True, "next_up": [],
               "leaving": [entry("C", None), entry("B", "09"), entry("A", "02")]}
    days = departures({"libraries": [library]}, today=date(2026, 1, 2))
    assert [(d["label"], d["titles"][0]["title"]) for d in days] == [
        ("Next run", "A"), ("In 7 days", "B"), ("No date yet", "C")]
