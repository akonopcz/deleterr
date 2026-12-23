# encoding: utf-8
"""One JSON report per run, kept for later review (first step of #349).

Unlike --report-json this also covers real runs, and it only records: a run
behaves the same with or without it. The files hold titles and rules, never
connection settings, so a reader needs this folder and not the config.
"""

import json
import os
import re
import tempfile
from datetime import datetime

from app import logger
from app.report import DryRunReport

HISTORY_DIR = "/config/reports"
HISTORY_VERSION = 1
KEEP_RUNS = 50
RUN_ID = re.compile(r"[0-9]{8}T[0-9]{12}")


def _iso(moment):
    return moment.astimezone().isoformat(timespec="seconds") if moment else None


class RunHistory(DryRunReport):
    """Collects what a run did. Deletions come from the run result, reasons from the rules."""

    def __init__(self):
        super().__init__()
        self._leaving = {}  # library name -> [entry]

    def leaving(self, library, plex_item, leaves_at):
        """A title in Leaving Soon after this run, and when it is due."""
        self._leaving.setdefault(library, []).append({
            "title": plex_item.title,
            "year": getattr(plex_item, "year", None),
            "leaves_at": _iso(leaves_at),
        })

    def discard(self, library):
        super().discard(library)
        self._leaving.pop(library, None)

    def add_library(self, library, media_type, instance, deleted, preview, moved=None):
        super().add_library(library, media_type, instance, deleted, preview, moved=moved)
        self.libraries[-1]["leaving"] = self._leaving.pop(library.get("name", "Unknown"), [])

    def _reasons(self):
        return {
            (lib["name"], lib["instance"], entry["title"], entry["year"]): entry["matched"]
            for lib in self.libraries
            for entry in lib["would_delete"] + lib["would_move"]
        }

    def to_run(self, result, library_failures):
        """The report of a finished run. Includes titles deleted before a library failed."""
        reasons = self._reasons()

        def entries(items):
            return [
                {
                    "title": item.title, "year": item.year, "type": item.media_type,
                    "library": item.library_name, "instance": item.instance_name,
                    "size_bytes": item.size_bytes,
                    "matched": reasons.get((item.library_name, item.instance_name, item.title, item.year), []),
                }
                for item in items
            ]

        status = "success"
        if library_failures:
            status = "partial" if self.libraries else "failed"
        return {
            "version": HISTORY_VERSION,
            "status": status,
            "dry_run": result.is_dry_run,
            "started_at": _iso(result.start_time),
            "finished_at": _iso(result.end_time),
            "deleted": entries(result.deleted_items),
            "moved": entries(result.moved_items),
            "libraries": [
                {key: lib[key] for key in ("name", "type", "instance", "leaving_soon", "leaving", "next_up", "kept", "notes")}
                for lib in self.libraries
            ],
            "failed_libraries": [{"name": name, "message": message} for name, message in library_failures],
        }


def run_ids(directory):
    """Ids of the stored runs, newest first."""
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    return sorted((n[:-5] for n in names if n.endswith(".json") and RUN_ID.fullmatch(n[:-5])), reverse=True)


def read_run(directory, run_id):
    """One stored run, or None when it is missing, unreadable or from another version."""
    if not RUN_ID.fullmatch(run_id):
        return None
    try:
        with open(os.path.join(directory, f"{run_id}.json"), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != HISTORY_VERSION:
        return None
    return {**data, "id": run_id}


def write_run(data, started_at, directory=None, keep=KEEP_RUNS):
    """Store a run and drop the oldest ones. Never raises: the run is already done."""
    directory = directory or HISTORY_DIR
    tmp_path = None
    try:
        # No makedirs: a missing /config means there is no place to keep history.
        if not os.path.isdir(directory):
            os.mkdir(directory)
        run_id = (started_at or datetime.now()).strftime("%Y%m%dT%H%M%S%f")
        fd, tmp_path = tempfile.mkstemp(dir=directory, prefix=".run_", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        # mkstemp creates 0600. A viewer may run as another user.
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, os.path.join(directory, f"{run_id}.json"))
        tmp_path = None
        for old in run_ids(directory)[keep:]:
            os.unlink(os.path.join(directory, f"{old}.json"))
    except Exception as e:
        logger.warning(f"Failed to store the run report in '{directory}': {e}")
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
