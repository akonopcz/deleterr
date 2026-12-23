"""Write made-up run reports to try the web view: python -m scripts.demo_reports FOLDER"""

import sys
from datetime import datetime, timedelta
from types import SimpleNamespace

from app.modules.notifications import DeletedItem, RunResult
from app.run_history import RunHistory, write_run

FILMS = [
    ("Nosferatu", 1922), ("Metropolis", 1927), ("The General", 1926), ("Safety Last!", 1923),
    ("The Kid", 1921), ("Sherlock Jr.", 1924), ("The Gold Rush", 1925), ("Faust", 1926),
    ("The Lost World", 1925), ("Wings", 1927), ("Sunrise", 1927), ("The Phantom of the Opera", 1925),
    ("Häxan", 1922), ("Girl Shy", 1924), ("The Freshman", 1925), ("Our Hospitality", 1923),
]
MOVIES = {"name": "Movies", "leaving_soon": {"duration": "7d"}}
KEPT = [
    ("last_watched_threshold", "watched 12 days ago"), ("exclude.genres", "horror"),
    ("added_at_threshold", "added 9 days ago"), ("exclude.trakt", "on a protected list"),
]


def _media(index):
    title, year = FILMS[index % len(FILMS)]
    return {"id": index, "title": title, "year": year, "sizeOnDisk": (3 + index * 7 % 19) * 10**9}


def write_demo(directory):
    now = datetime.now()
    for week in range(8, -1, -1):
        start = now - timedelta(weeks=week, minutes=5)
        dry_run, failed = week == 8, week == 3
        history = RunHistory()
        deleted = [_media(week * 3 + n) for n in range(1 + week * 5 % 6)]
        for media in deleted:
            history.matched("Movies", media, [
                {"rule": "last_watched_threshold", "value": 180, "detail": "no watch history"},
                {"rule": "added_at_threshold", "value": 90, "detail": f"added {200 + media['id']} days ago"},
            ])
        for n in range(12):
            history.kept("Movies", _media(week * 3 + 6 + n), *KEPT[n % len(KEPT)])
        waiting = [_media(week * 3 + 20 + n) for n in range(5)]
        if not dry_run:
            for media, days in zip(waiting, (1, 1, 3, 7, 7)):
                item = SimpleNamespace(title=media["title"], year=media["year"])
                history.leaving("Movies", item, start + timedelta(days=days))
        history.add_library(MOVIES, "movie", "Radarr", deleted, waiting)
        result = RunResult(
            is_dry_run=dry_run, start_time=start, end_time=start + timedelta(minutes=4),
            deleted_items=[DeletedItem.from_radarr(media, "Movies", "Radarr") for media in deleted],
        )
        failures = [("TV Shows", "Sonarr did not answer")] if failed else []
        write_run(history.to_run(result, failures), start, directory)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    write_demo(sys.argv[1])
