"""Load one season of NHL schedule and results into the raw layer.

Run it with:  uv run python -m ingest.schedule --season 20252026

The stats API's game list is the independent cross-check, not a source the rest of the ingest depends on. If it cannot be
fetched (it answered HTTP 400 "Invalid filter" to every request from 2026-12-03), the copy stored last time gives the
date range of the weekly schedule walk, and the run carries on. The data checks then list the games the stored copy is
too old to know about in checks.season_in_progress_notes (docs/decisions.md, 2026-12-09).
"""

import argparse
import json
from datetime import date

from ingest.nhl_api import NhlApiClient, NhlApiError
from ingest.raw_loader import connect, ensure_log, ensure_table, load_response, log_season_done

JOB = "schedule"

WEB_API = "https://api-web.nhle.com/v1"
STATS_API = "https://api.nhle.com/stats/rest/en"

SEASON_TABLE = "nhl_stats__season"
GAME_TABLE = "nhl_stats__game"
SCHEDULE_TABLE = "nhl_web__schedule"

# The longest season on record spans about 55 weeks. This stops a runaway loop if the API ever misbehaves.
MAX_WEEKS = 80


def season_id(text):
    """Check that a season looks like 20252026 (two consecutive years)."""
    if not (text.isdigit() and len(text) == 8 and int(text[4:]) == int(text[:4]) + 1):
        raise argparse.ArgumentTypeError(f"{text!r} is not a season ID like 20252026")
    return int(text)


def game_date_range(game_list_body):
    """First and last game date in a season's game list, or None if it lists no games.

    The game list is used rather than the season facts because the facts leave out
    preseason dates for most seasons, and one season (20042005) has no facts at all.
    """
    dates = [game["gameDate"][:10] for game in json.loads(game_list_body)["data"]]
    if not dates:
        return None
    return date.fromisoformat(min(dates)), date.fromisoformat(max(dates))


def stored_game_list(con, season):
    """(body, loaded_at) of the newest game list stored for the season, or None if there is none."""
    ensure_table(con, GAME_TABLE)
    return con.execute(
        f"select payload::varchar, loaded_at from raw.{GAME_TABLE} where season = ? order by loaded_at desc limit 1",
        [season],
    ).fetchone()


def stored_games(con, season, game_types):
    """{game_id: (game date, game type, is_final)} of the season's games of these types, from what is already stored.

    Both stored sources are read: the newest weekly schedule response for each week, and the newest game list. A game in
    either counts, so a game list the NHL stopped serving does not hide newer games. Where both hold a game, the
    weekly schedule gives the date (it is refreshed every night), and the game is finished if either says so.
    Finished means what staging means: game state FINAL or OFF in the weekly schedule, and in the game list state 6 or 7
    with a last period ("if necessary" playoff games never played are left out).
    """
    ensure_table(con, GAME_TABLE)
    ensure_table(con, SCHEDULE_TABLE)
    types = sorted({int(game_type) for game_type in game_types})
    rows = con.execute(
        f"""
        with list_games as (
            select (game ->> 'id')::bigint as game_id, (game ->> 'gameDate')[1:10] as game_date,
                (game ->> 'gameType')::integer as game_type,
                coalesce((game ->> 'gameStateId')::integer in (6, 7) and (game ->> 'period') is not null, false)
                    as is_final
            from (
                select unnest(json_extract(payload, '$.data[*]')) as game
                from (select payload from raw.{GAME_TABLE} where season = $season order by loaded_at desc limit 1)
            )
        ),
        weeks as (
            select payload, loaded_at from raw.{SCHEDULE_TABLE}
            where season = $season
            qualify row_number() over (partition by source_url order by loaded_at desc) = 1
        ),
        days as (
            select loaded_at, unnest(json_extract(payload, '$.gameWeek[*]')) as day from weeks
        ),
        schedule_games as (
            select (game ->> 'id')::bigint as game_id, day ->> 'date' as game_date,
                (game ->> 'gameType')::integer as game_type,
                coalesce(game ->> 'gameState' in ('FINAL', 'OFF'), false) as is_final
            from (select loaded_at, day, unnest(json_extract(day, '$.games[*]')) as game from days)
            -- A week can spill into the neighbouring season; a game can sit in more than one week's response.
            where (game ->> 'season')::integer = $season
            qualify row_number() over (partition by (game ->> 'id')::bigint order by loaded_at desc) = 1
        )
        select
            coalesce(schedule_games.game_id, list_games.game_id),
            coalesce(schedule_games.game_date, list_games.game_date),
            coalesce(schedule_games.game_type, list_games.game_type),
            coalesce(schedule_games.is_final, false) or coalesce(list_games.is_final, false)
        from schedule_games
        full outer join list_games on list_games.game_id = schedule_games.game_id
        where list_contains($types, coalesce(schedule_games.game_type, list_games.game_type))
        order by 1
        """,
        {"season": season, "types": types},
    ).fetchall()
    return {game_id: (date.fromisoformat(day), game_type, is_final) for game_id, day, game_type, is_final in rows}


def run(season, client, con, verbose=True):
    """Fetch and store everything for one season. Returns {table: [fetched, added]}."""
    counts = {SEASON_TABLE: [0, 0], GAME_TABLE: [0, 0], SCHEDULE_TABLE: [0, 0]}
    for table in counts:
        ensure_table(con, table)

    def say(text):
        if verbose:
            print(text)

    def fetch_and_load(table, url):
        body = client.fetch(url)
        added = load_response(con, table, url, season, body)
        counts[table][0] += 1
        counts[table][1] += added
        say(f"  {'new      ' if added else 'unchanged'}  {url}")
        return body

    say("Season facts")
    season_body = fetch_and_load(SEASON_TABLE, f"{STATS_API}/season?cayenneExp=id={season}")
    if not json.loads(season_body)["data"]:
        # Not an error: the NHL has no facts for a season that was never played.
        say(f"  note: the NHL has no season facts for {season}")

    say("Game list")
    try:
        game_list_body = fetch_and_load(GAME_TABLE, f"{STATS_API}/game?cayenneExp=season={season}")
    except NhlApiError as error:
        stored = stored_game_list(con, season)
        if stored is None:
            raise
        game_list_body, stored_at = stored
        # The status only, never the response.
        say(f"  unavailable  game list (HTTP {error.status_code or 'no response'}): using the copy stored {stored_at:%Y-%m-%d}")
    date_range = game_date_range(game_list_body)
    if date_range is None:
        say(f"  note: the NHL lists no games for {season}")
        return counts

    # Walk the weekly schedule from the first game date to the last, following the
    # "next week" date that each response gives us. The API skips weeks without games.
    first_day, last_day = date_range
    say(f"Weekly schedule, {first_day} to {last_day}")
    week_start = first_day
    for _ in range(MAX_WEEKS):
        body = fetch_and_load(SCHEDULE_TABLE, f"{WEB_API}/schedule/{week_start}")
        next_start = json.loads(body).get("nextStartDate")
        if not next_start:
            break
        next_start = date.fromisoformat(next_start)
        if next_start <= week_start or next_start > last_day:
            break
        week_start = next_start
    else:
        raise RuntimeError(f"Schedule walk did not finish within {MAX_WEEKS} weeks")

    return counts


def totals(counts):
    """(requests made, new rows stored) across all tables."""
    return sum(fetched for fetched, _ in counts.values()), sum(added for _, added in counts.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--season", type=season_id, required=True, help="for example 20252026")
    args = parser.parse_args()

    con = connect()
    client = NhlApiClient()
    try:
        ensure_log(con)
        counts = run(args.season, client, con)
        log_season_done(con, JOB, args.season, *totals(counts))
    finally:
        client.close()
        con.close()

    print()
    print(f"Season {args.season} summary")
    for table, (fetched, added) in counts.items():
        print(f"  raw.{table:<20} fetched {fetched:>3}   new rows {added:>3}")
    print(f"  total new rows: {totals(counts)[1]}")


if __name__ == "__main__":
    main()
