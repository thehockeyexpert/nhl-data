import json
from datetime import date

import duckdb
import pytest

from ingest import schedule
from ingest.nhl_api import NhlApiError
from ingest.raw_loader import ensure_table, load_response

S = 20262027


def list_game(game_id, day, state=7, period=3, game_type=2):
    return {"id": game_id, "gameType": game_type, "gameStateId": state, "period": period, "gameDate": day}


def schedule_week(day, games, next_start=None):
    """A made-up weekly schedule response with one day of games: (game_id, gameState, gameType, season)."""
    return json.dumps({
        "nextStartDate": next_start,
        "gameWeek": [{"date": day, "games": [
            {"id": game_id, "gameState": state, "gameType": game_type, "season": season}
            for game_id, state, game_type, season in games]}],
    })


@pytest.fixture
def con():
    """A throwaway in-memory database. Nothing touches MotherDuck."""
    con = duckdb.connect(":memory:")
    for table in (schedule.GAME_TABLE, schedule.SCHEDULE_TABLE, schedule.SEASON_TABLE):
        ensure_table(con, table)
    yield con
    con.close()


def test_games_come_from_the_schedule_and_the_game_list_together(con):
    # The game list stopped on Dec 2: it knows game 1 as finished and game 2 as not played yet.
    load_response(con, schedule.GAME_TABLE, "list", S, json.dumps({"data": [
        list_game(1, "2026-12-01"), list_game(2, "2026-12-05", state=1, period=None),
        list_game(5, "2026-09-25", game_type=1)]}))
    # The weekly schedule, refreshed since: game 2 is final, game 3 is new and final, game 4 is still to come,
    # and a game of the next season in the same week is left out.
    load_response(con, schedule.SCHEDULE_TABLE, "week", S, schedule_week("2026-12-05", [
        (2, "OFF", 2, S), (3, "FINAL", 3, S), (4, "FUT", 2, S), (9, "FINAL", 2, S + 10001)]))
    assert schedule.stored_games(con, S, (2, 3)) == {
        1: (date(2026, 12, 1), 2, True),
        2: (date(2026, 12, 5), 2, True),
        3: (date(2026, 12, 5), 3, True),
        4: (date(2026, 12, 5), 2, False),
    }


def test_the_newest_copy_of_a_week_wins(con):
    load_response(con, schedule.SCHEDULE_TABLE, "week", S, schedule_week("2026-12-05", [(2, "FUT", 2, S)]))
    load_response(con, schedule.SCHEDULE_TABLE, "week", S, schedule_week("2026-12-05", [(2, "OFF", 2, S)]))
    assert schedule.stored_games(con, S, (2,)) == {2: (date(2026, 12, 5), 2, True)}


class GameListBroken:
    """The NHL API as on 2026-12-03: the game list answers 400, everything else works."""

    def __init__(self):
        self.urls = []

    def fetch(self, url):
        self.urls.append(url)
        if "/game?" in url:
            raise NhlApiError(f"HTTP 400 for {url}", 400)
        if "/season?" in url:
            return json.dumps({"data": [{"id": S}], "total": 1})
        return schedule_week(url.rsplit("/", 1)[1], [(7, "FINAL", 2, S)], next_start=None)


def test_a_broken_game_list_falls_back_to_the_stored_copy(con, capsys):
    load_response(con, schedule.GAME_TABLE, schedule.STATS_API + f"/game?cayenneExp=season={S}", S,
                  json.dumps({"data": [list_game(1, "2026-10-07"), list_game(2, "2027-04-15", state=1, period=None)]}))
    client = GameListBroken()
    counts = schedule.run(S, client, con)
    # Nothing new stored for the game list; the weekly schedule walk still starts from the stored first date.
    assert counts[schedule.GAME_TABLE] == [0, 0]
    assert counts[schedule.SCHEDULE_TABLE] == [1, 1]
    assert client.urls[-1].endswith("/schedule/2026-10-07")
    out = capsys.readouterr().out
    assert "unavailable  game list (HTTP 400)" in out


def test_a_broken_game_list_with_nothing_stored_still_fails(con):
    with pytest.raises(NhlApiError):
        schedule.run(S, GameListBroken(), con, verbose=False)
