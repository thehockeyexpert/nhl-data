"""Load per-game goalie stats for one season, and the official team season totals, into the raw layer.

Run one season with:   uv run python -m ingest.goalies --season 20252026
Many seasons with:     uv run python -m ingest.backfill --job goalies --from 20262027 --to 19171918
Team season totals:    uv run python -m ingest.goalies --team-seasons
"""

import argparse
import json
from urllib.parse import quote

from ingest.nhl_api import NhlApiClient
from ingest.raw_loader import connect, ensure_log, ensure_table, load_response, log_season_done
from ingest.schedule import season_id, totals

JOB = "goalie_games"

STATS_API = "https://api.nhle.com/stats/rest/en"
GOALIE_TABLE = "nhl_stats__goalie_game"
TEAM_SEASON_TABLE = "nhl_stats__team_season"

# Regular season and playoffs. Preseason is not needed for the goalie questions.
GAME_TYPES = (2, 3)

# The stats API returns at most this many rows per request, even with limit=-1.
ROW_CAP = 10_000

# Since 2026-11-20 the stats API ignores limit=-1 and returns at most 100 rows per request, while "total" still
# counts every row. So every report is fetched in pages of this size, in a fixed order (see fetch_all).
PAGE_SIZE = 100
ALL_ROWS = "start=0&limit=-1"

TEAM_SEASONS_URL = (
    f"{STATS_API}/team/summary?isAggregate=false&isGame=false&start=0&limit=-1&cayenneExp=gameTypeId=2"
)


# The columns that make a row unique in each report: the order of the pages.
GOALIE_KEYS = ("gameId", "playerId")
TEAM_SEASON_KEYS = ("seasonId", "teamId")


class WindowTooLargeError(RuntimeError):
    """A response hit the API's row cap, so rows may be missing."""


def goalie_url(season, game_type):
    return (
        f"{STATS_API}/goalie/summary?isAggregate=false&isGame=true&start=0&limit=-1"
        f"&cayenneExp=seasonId={season} and gameTypeId={game_type}"
    )


def check_window(body, url):
    """Refuse a response that reached the row cap: the window would be cut off silently."""
    total = json.loads(body)["total"]
    if total >= ROW_CAP:
        raise WindowTooLargeError(f"{total} rows at {url}: the window must be split before loading")


class IncompleteResponseError(RuntimeError):
    """The pages of a report did not add up to the number of rows the NHL reported."""


def page_url(url, sort_keys, start, page_size=PAGE_SIZE):
    """`url` (written with start=0&limit=-1) for one page, sorted by `sort_keys` so the pages never overlap."""
    if ALL_ROWS not in url:
        raise ValueError(f"expected {ALL_ROWS} in {url}")
    sort = json.dumps([{"property": key, "direction": "ASC"} for key in sort_keys], separators=(",", ":"))
    return url.replace(ALL_ROWS, f"sort={quote(sort, safe='')}&start={start}&limit={page_size}")


def fetch_all(client, url, sort_keys, page_size=PAGE_SIZE):
    """Every row of the report at `url`, fetched page by page, as one body: {"data": [...], "total": n}.

    `url` is still what gets stored as source_url, so the raw layer keeps one history per report.
    Refuses a report that reaches ROW_CAP (split the window first), and a set of pages that does not add up to
    "total" with every row once, so a cut-off report is never stored as if it were complete.
    """
    rows, total, start = [], None, 0
    while True:
        page = json.loads(client.fetch(page_url(url, sort_keys, start, page_size)))
        if total is None:
            total = page["total"]
            if total >= ROW_CAP:
                raise WindowTooLargeError(f"{total} rows at {url}: the window must be split before loading")
        elif page["total"] != total:
            raise IncompleteResponseError(f"the row count changed from {total} to {page['total']} between pages at {url}")
        rows.extend(page["data"])
        start += page_size
        if start >= total or not page["data"]:
            break
    distinct = {tuple(row.get(key) for key in sort_keys) for row in rows}
    if len(rows) != total or len(distinct) != total:
        raise IncompleteResponseError(
            f"{len(rows)} rows ({len(distinct)} distinct) in the pages, {total} reported, at {url}")
    return json.dumps({"data": rows, "total": total}, separators=(",", ":"), ensure_ascii=False)


def run(season, client, con, verbose=True):
    """Fetch and store one season's goalie games. Returns {table: [fetched, added]}."""
    counts = {GOALIE_TABLE: [0, 0]}
    ensure_table(con, GOALIE_TABLE)
    for game_type in GAME_TYPES:
        url = goalie_url(season, game_type)
        body = fetch_all(client, url, GOALIE_KEYS)
        added = load_response(con, GOALIE_TABLE, url, season, body)
        counts[GOALIE_TABLE][0] += 1
        counts[GOALIE_TABLE][1] += added
        if verbose:
            # Counts only, never response content.
            print(f"  {'new      ' if added else 'unchanged'}  {season} game type {game_type}")
    return counts


def load_team_seasons(client, con):
    """Fetch and store the official regular-season totals for every team-season. Returns True if added."""
    ensure_table(con, TEAM_SEASON_TABLE, seasonal=False)
    body = fetch_all(client, TEAM_SEASONS_URL, TEAM_SEASON_KEYS)
    added = load_response(con, TEAM_SEASON_TABLE, TEAM_SEASONS_URL, None, body)
    print(f"  {'new      ' if added else 'unchanged'}  {TEAM_SEASON_TABLE}")
    return added


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--season", type=season_id, help="for example 20252026")
    group.add_argument("--team-seasons", action="store_true", help="load the official team season totals")
    args = parser.parse_args()

    con = connect()
    client = NhlApiClient()
    try:
        if args.team_seasons:
            load_team_seasons(client, con)
        else:
            ensure_log(con)
            counts = run(args.season, client, con)
            log_season_done(con, JOB, args.season, *totals(counts))
            print(f"  requests {totals(counts)[0]}, new rows {totals(counts)[1]}")
    finally:
        client.close()
        con.close()


if __name__ == "__main__":
    main()
