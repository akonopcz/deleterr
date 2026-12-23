# encoding: utf-8
"""Read-only web view of the stored run reports (prototype).

    python -m app.web --reports /config/reports

A process of its own: it needs only the reports folder, never the config or a
connection to Plex, Radarr or Sonarr. There is no login, so it listens on
localhost unless told otherwise.
"""

import argparse
from collections import defaultdict
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from jinja2 import Environment, FileSystemLoader

from app.run_history import HISTORY_DIR, read_run, run_ids

HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
        "base-uri 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


def _size(value):
    value = float(value or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1000:
            return f"{value:.0f} {unit}"
        value /= 1000
    return f"{value:.1f} TB"


def _when(value):
    return datetime.fromisoformat(value).astimezone().strftime("%d %b %Y, %H:%M") if value else "unknown"


def _local_day(value):
    return datetime.fromisoformat(value).astimezone().date() if value else None


def _day(value):
    return value.strftime("%a %d %b")


def _countdown(days):
    if days <= 0:
        return "Next run"
    return "Tomorrow" if days == 1 else f"In {days} days"


def _freed(run):
    return sum(item["size_bytes"] or 0 for item in run["deleted"])


def departures(run, today=None):
    """Titles in Leaving Soon grouped by the day they go. Undated ones come last."""
    today = today or datetime.now().astimezone().date()
    days = defaultdict(list)
    for library in run["libraries"]:
        if not library["leaving_soon"]:
            continue
        # A dry run tags nothing, so it has no dates, only what it would tag.
        for entry in library["leaving"] or library["next_up"]:
            leaves_at = entry.get("leaves_at")
            day = _local_day(leaves_at)
            days[day].append({**entry, "library": library["name"]})
    return [
        {
            "label": _countdown((day - today).days) if day else "No date yet",
            "date": _day(day) if day else "",
            "titles": sorted(days[day], key=lambda e: e["title"] or ""),
        }
        for day in sorted(days, key=lambda d: (d is None, d or today))
    ]


def kept_by_rule(run, query=""):
    """Kept titles grouped by the rule that kept them, the biggest group first."""
    rules = defaultdict(list)
    for library in run["libraries"]:
        for entry in library["kept"]:
            if query.lower() in (entry["title"] or "").lower():
                rules[entry["rule"]].append({**entry, "library": library["name"]})
    return sorted(rules.items(), key=lambda group: -len(group[1]))


def _environment():
    env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates" / "web"), autoescape=True)
    env.filters.update(size=_size, when=_when)
    return env


class Handler(BaseHTTPRequestHandler):
    reports = HISTORY_DIR
    env = _environment()
    timeout = 10  # seconds, so an idle client cannot hold a thread
    server_version = "deleterr"
    sys_version = ""

    def do_GET(self):
        url = urlsplit(self.path)
        try:
            page = self._page(url.path, parse_qs(url.query))
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            self.log_error("could not render %s: %r", url.path, e)
            self._send(500, self._render("message.html", title="This report cannot be shown",
                                         text="The file does not have the expected content. See the log for details."))
            return
        if page is None:
            self._send(404, self._render("message.html", title="Page not found",
                                         text="The run may have been removed, only the latest ones are kept."))
            return
        self._send(200, page)

    def _page(self, path, query):
        if path == "/":
            runs = [run for run in (read_run(self.reports, i) for i in run_ids(self.reports)) if run]
            for run in runs:
                run["freed"] = _freed(run)
            return self._render(
                "overview.html", runs=runs, latest=runs[0] if runs else None,
                days=departures(runs[0]) if runs else [],
                most=max((run["freed"] for run in runs), default=0) or 1,
            )
        if path.startswith("/runs/"):
            run = read_run(self.reports, path.removeprefix("/runs/"))
            if run is None:
                return None
            search = query.get("q", [""])[0].strip()
            return self._render(
                "run.html", run=run, freed=_freed(run),
                # Counted from the run, an old one would only show days gone by.
                days=departures(run, _local_day(run["started_at"])),
                kept=kept_by_rule(run, search), search=search,
                kept_total=sum(len(library["kept"]) for library in run["libraries"]),
            )
        return None

    def _render(self, template, **values):
        return self.env.get_template(template).render(**values)

    def _send(self, status, page):
        body = page.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for name, value in HEADERS.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)


def make_server(reports, host="127.0.0.1", port=8484):
    return ThreadingHTTPServer((host, port), type("ReportsHandler", (Handler,), {"reports": str(reports)}))


def main():
    parser = argparse.ArgumentParser(description="Deleterr - read-only view of past runs")
    parser.add_argument("--reports", default=HISTORY_DIR, help="Folder with the run reports")
    parser.add_argument("--host", default="127.0.0.1", help="Address to listen on. There is no login, keep it private")
    parser.add_argument("--port", type=int, default=8484)
    args = parser.parse_args()
    with make_server(args.reports, args.host, args.port) as server:
        print(f"Showing {args.reports} on http://{args.host}:{args.port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
