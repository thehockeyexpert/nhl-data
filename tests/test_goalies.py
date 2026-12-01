import json

import duckdb
import pytest

from ingest import backfill, goalies
from ingest.raw_loader import is_season_done
from tests.fake_stats_api import page


class FakeStats:
    """Stands in for the stats API's goalie and team reports."""

    def __init__(self, rows=2, fail_on=None):
        self.urls = []
        self.rows = rows
        self.fail_on = fail_on

    def fetch(self, url):
        if self.fail_on and self.fail_on in url:
            raise KeyboardInterrupt
        self.urls.append(url)
        return page(url, self.rows, lambda i: {"gameId": i, "playerId": 1, "seasonId": 1, "teamId": i, "secret": "x"})


@pytest.fixture
def con():
    con = duckdb.connect(":memory:")
    yield con
    con.close()


def test_one_season_is_two_requests_regular_season_and_playoffs(con):
    client = FakeStats()
    assert goalies.run(20252026, client, con, verbose=False) == {goalies.GOALIE_TABLE: [2, 2]}
    assert client.urls == [goalies.page_url(goalies.goalie_url(20252026, t), goalies.GOALIE_KEYS, 0) for t in (2, 3)]
    assert con.execute("SELECT count(*), min(season) FROM raw.nhl_stats__goalie_game").fetchone() == (2, 20252026)


def test_a_window_at_the_row_cap_is_refused_and_nothing_is_stored(con):
    with pytest.raises(goalies.WindowTooLargeError):
        goalies.run(20252026, FakeStats(rows=goalies.ROW_CAP), con, verbose=False)
    assert con.execute("SELECT count(*) FROM raw.nhl_stats__goalie_game").fetchone()[0] == 0


def test_rerun_with_unchanged_content_adds_nothing(con):
    goalies.run(20252026, FakeStats(), con, verbose=False)
    assert goalies.run(20252026, FakeStats(), con, verbose=False) == {goalies.GOALIE_TABLE: [2, 0]}


def test_backfill_job_goalies_logs_and_resumes(con):
    with pytest.raises(KeyboardInterrupt):
        backfill.backfill([20252026, 20242025], FakeStats(fail_on="seasonId=20242025 and gameTypeId=3"),
                          con, job=goalies)
    assert is_season_done(con, goalies.JOB, 20252026)
    assert not is_season_done(con, goalies.JOB, 20242025)
    # The schedule job's log is separate: a goalie season does not count as a schedule season.
    assert not is_season_done(con, "schedule", 20252026)

    resumed = FakeStats()
    assert backfill.backfill([20252026, 20242025], resumed, con, job=goalies) == (1, 1, 2)
    assert all("20242025" in u for u in resumed.urls)
    assert con.execute("SELECT count(*) FROM raw.nhl_stats__goalie_game").fetchone()[0] == 4


def test_team_seasons_is_one_unseasoned_row(con, capsys):
    assert goalies.load_team_seasons(FakeStats(), con) is True
    assert goalies.load_team_seasons(FakeStats(), con) is False
    assert con.execute("SELECT count(*), count(season) FROM raw.nhl_stats__team_season").fetchone() == (1, 0)
    assert "secret" not in capsys.readouterr().out


def test_progress_output_never_contains_response_content(con, capsys):
    goalies.run(20252026, FakeStats(), con)
    assert "secret" not in capsys.readouterr().out


class PagedStats:
    """Pages like the real API since 2026-11-20; `broken` makes it misbehave the way a cut-off report would."""

    def __init__(self, total, broken=None):
        self.urls = []
        self.total = total
        self.broken = broken

    def fetch(self, url):
        self.urls.append(url)
        if self.broken == "same page every time":
            url = url.replace(url[url.index("start="):url.index("&limit")], "start=0")
        total = self.total + 1 if self.broken == "total grows" and len(self.urls) > 1 else self.total
        return page(url, total, lambda i: {"gameId": i, "playerId": 1})


def test_a_report_is_fetched_in_pages_of_100_and_stored_whole(con):
    client = PagedStats(total=250)
    url = goalies.goalie_url(20252026, 2)
    body = goalies.fetch_all(client, url, goalies.GOALIE_KEYS)
    assert [int(u.split("start=")[1].split("&")[0]) for u in client.urls] == [0, 100, 200]
    assert all("limit=100" in u and "sort=" in u and "limit=-1" not in u for u in client.urls)
    stored = json.loads(body)
    assert stored["total"] == 250 and [row["gameId"] for row in stored["data"]] == list(range(250))


def test_the_stored_source_url_is_the_whole_report_not_a_page(con):
    goalies.run(20252026, PagedStats(total=150), con, verbose=False)
    urls = [u for (u,) in con.execute("SELECT source_url FROM raw.nhl_stats__goalie_game").fetchall()]
    assert urls == [goalies.goalie_url(20252026, 2), goalies.goalie_url(20252026, 3)]


def test_pages_that_do_not_add_up_are_refused_and_nothing_is_stored(con):
    # What the API did from 2026-11-20 with limit=-1: the same first 100 rows, while "total" counted them all.
    with pytest.raises(goalies.IncompleteResponseError):
        goalies.run(20252026, PagedStats(total=250, broken="same page every time"), con, verbose=False)
    assert con.execute("SELECT count(*) FROM raw.nhl_stats__goalie_game").fetchone()[0] == 0


def test_a_total_that_changes_between_pages_is_refused(con):
    with pytest.raises(goalies.IncompleteResponseError):
        goalies.fetch_all(PagedStats(total=250, broken="total grows"), goalies.goalie_url(20252026, 2),
                          goalies.GOALIE_KEYS)


def test_page_urls_need_the_whole_report_form():
    with pytest.raises(ValueError):
        goalies.page_url("https://example.test/report?start=0&limit=50", goalies.GOALIE_KEYS, 0)
