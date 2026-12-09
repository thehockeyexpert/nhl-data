# NHL data platform

Ingest NHL data with Python, store in MotherDuck, transform with dbt, and eventually query it conversationally.
The owner is new to Python and dbt: explain changes in plain language.

## Hard rules
- PUBLIC repo. Never commit secrets or data files (.json, .csv, .parquet, .duckdb).
- The MotherDuck token lives in the env var `motherduck_token`. Never print, log, or write it.
- Use uv for everything Python (`uv add`, `uv run`). No pip, no manual venvs.
- No MoneyPuck data for now.
- GeoNames (birthplace coordinates) is CC BY 4.0: anything public built from it credits GeoNames. No paid or per-request geocoding services.
- No NHL data files in the public repo: no API responses, extracts or exports, in any format. The repo holds code, docs and our own decisions (seeds) only.
- Nothing from the NHL is printed in logs: ingest output reports counts, timings and status only, never response content.
- The NHL endpoints are unofficial and unlicensed, used for personal use only. See `docs/decisions.md` (2026-10-14).
- Public content is facts and figures, plus these images only, each credited in the caption (decided 2026-11-11,
  `docs/decisions.md`; rules in `style/style_guide.md`, "NHL logos and headshots"): NHL team logos (the NHL's SVGs),
  player headshots from the NHL API, Wikimedia Commons photos under CC BY, CC BY-SA or public domain (photographer
  and licence credited), and photos the owner saves in `assets/nhl/photos/` with a `credit:` field.
  Never: automatic downloads from Getty, Imagn, team sites or image searches; AI-generated pictures of real players;
  any NHL image committed to the repo (`assets/` is git-ignored). Video (NHL footage) is not covered: not allowed.
- Budget: total running costs aim for about $10 a month and never exceed $30. Before adding anything that could cost money (a service, a paid plan, a heavier schedule, a larger load), estimate its monthly cost and ask the owner first. See `docs/decisions.md` (2026-10-15).

## Layers (schemas in the single MotherDuck database `nhl`)
- `raw`: JSON exactly as received, plus `source_url` and `loaded_at`. Append-only. Written only by `ingest/`.
  Exception: the GeoNames tables (`geonames__*`) hold one row per line of the downloaded file and are replaced on each
  refresh, not appended (decided 2026-10-19).
  Exception: `nhl_web__pbp_shot` holds one row per shot event, `nhl_web__pbp_event` one per hit or penalty
  (from 2026-11-11) and `nhl_web__pbp_play` one per faceoff, giveaway, takeaway, stoppage or period start or end
  (from 2026-11-13), each exactly as received; the full play-by-play
  responses stay as gzip files on the owner's laptop, outside the repo (decided 2026-11-10).
  Exception: `nhl_stats__shift` holds one row per shift-chart entry (2010-11 on), each exactly as received; the full
  charts stay as gzip files on the laptop (decided 2026-11-13). From 2026-11-14 (option A, decided; first prune
  by the owner after 2026-11-21) it keeps only the season in progress; older seasons are deleted by
  `ingest.prune_shifts` after checks, the one delete allowed in `raw`. `stg_nhl_stats__shifts` and `fct_shifts` must never be fully rebuilt (`full_refresh=false`).
  Exception: `nhl_web__player_season_total` holds one row per season-total entry of a player page, each exactly as
  received; the full pages stay as gzip files on the laptop (decided 2026-11-11).
- `staging`: one dbt model per raw table. Unpack JSON, rename, cast types, dedupe. No business logic.
- `marts`: analysis-ready tables built from staging (`fct_games`, `dim_teams`, `dim_team_season`, `dim_birthplaces`).
- `reference`: dbt seeds, small hand-written CSVs in `dbt/seeds/` holding our own decisions (labels, overrides, exceptions). Never NHL data.
- `checks`: `check_failures` (every row that breaks a data check), `season_status` (which seasons count as finished) and `season_in_progress_notes` (postponed or pending games; never fails).

## Data tiers
- Tier 1: all-history schedule, results, game-level stats. Small.
- Tier 2: play-by-play (all history; goals and penalties only in early eras) and shifts. Heavy; backfilled from the laptop. Do not start a load without being asked.
- Tier 2 storage (decided 2026-11-10): raw play-by-play is kept as compressed files on the laptop (`NHL_PBP_DIR`, default
  `~/nhl-data-files/play_by_play`), never in the repo; only the modelled events (shots) are bulk-loaded into `raw`.

## Folders
- `ingest/`: Python that fetches from the NHL API and loads `raw`.
- `dbt/`: the dbt project (`models/staging`, `models/marts`, `macros`).
- `tests/`: Python tests for the ingest code.
- `docs/`: metric definitions, and `data_coverage.md` (where the data is thin or different by era; read it before answering historical questions).
- `analyst/`: golden questions for checking the conversational query layer. `question_inbox.md` (gitignored, on the
  laptop only) is the owner's list of questions to triage: answerable now, needs a load or definition, or not in NHL data.
- `.github/workflows/`: `geonames.yml` (GeoNames refresh, quarterly and on demand) and `daily.yml`, the daily run (06:23 UTC: ingest the current season, per-game team stats, play-by-play shots, hits, penalties and play events, shifts and shootout totals included, then the nightly dbt build; on Sundays the records lists and the full build). Its logs are public.
- `data/`: local scratch, gitignored.
- `instagram/`: Instagram images drawn from MotherDuck (`carousel.py` story carousels; `make_post.py` shared drawing
  helpers and the older single post), following `style/`. Images are saved outside the repo.
- `style/`: the style guide, `style.json` and `new_post_prompt.md`. The reference designs (`style/*.html`) stay on the
  laptop and are gitignored.
- `carousels/`: one YAML file per post. See `carousels/README.md`.
- `reels/`: one YAML file per Reel (a game-by-game race, rendered as an MP4 by `instagram/race.py`). See `reels/README.md`.

## Instagram posts
- **Every post is a story carousel of 3 to 20 slides** ("Story carousels" in `style/style_guide.md`; slide types in
  `carousels/README.md`), written by `style/story_playbook.md`: the arc, hooks and chart choice. Types may come in any
  order and repeat; cut any slide without honest data.
- The only fixed element on a slide is the handle, bottom right: no header label, slide counter, hairline frame or
  source line. The NHL credit goes in the caption: "Data: NHL.", or "Data, logos and headshots: NHL." when an NHL logo
  or headshot is used, plus every photo's credit.
- Mixed mode by default (hook, reveal, conclusion, statement, question and guess dark; the rest light);
  `--mode light|dark` overrides. The accent is the subject's team or country, with the contrast rule.
- **Drafting a story** (`style/new_post_prompt.md`): first test the story against MotherDuck and say so if it doesn't
  hold. Then draft `carousels/<name>.yml` with the slides the story needs and a caption crediting "Data: NHL", and show the owner
  the text before rendering. Every number comes from a query you ran, saved under `facts:` with dates pinned, and is
  re-checked on render. No claims that aren't in the data.
- Every piece of text must add something new; never repeat a fact already on the slide. When in doubt, cut it.
- Check the schedule length in `dim_seasons` before any pace or share of a season (2026-27 has 84 games per team).
- Commit only the YAML for a new post, after showing the owner the diff.

## Conventions
- Python does fetching and loading only; all cleaning happens in dbt SQL.
- All HTTP goes through `ingest/nhl_api.py`; all raw writes go through `ingest/raw_loader.py`.
- Ingest jobs are safe to rerun and are polite to the NHL API (pacing, retries).
- Before answering any question about NHL data through MotherDuck (the MCP tools or any query), read `docs/motherduck_guide.md` and follow it.
- Naming: snake_case; staging models `stg_<source>__<entity>`; marts `fct_` / `dim_`.
- Seasons use the NHL's 8-digit ID, e.g. `20252026`. The first season being built end to end is `20252026`.
- Every dbt model has a description and at least a uniqueness and not-null test on its key.

## What we have learned about the data
- Sources: the weekly schedule (`api-web.nhle.com/v1/schedule/{date}`) is the main source for games. The stats API game list is an independent cross-check, and the stats API season facts supply the expected counts. The ingest reads games from the stored weekly schedule and game list together, and carries on with the stored game list when the NHL won't serve it (HTTP 400 from 2026-12-03; `docs/decisions.md`, 2026-12-09).
- `game_date` is the North American calendar date the NHL lists the game under, not the UTC date. A late West Coast game has a `start_time_utc` on the following day. Use `game_date` for "games on a date".
- Scores are final scores as the NHL reports them, so a shootout win counts as one goal. `last_period_type` is REG, OT or SO.
- The game list includes scheduled "if necessary" playoff games that were never played (`is_final` false). The weekly schedule leaves them out.
- Game type labels live in `dbt/seeds/game_type_labels.csv`, keyed by season and type. 1 = preseason, 2 = regular, 3 = playoff. Other types are labelled per season; `docs/game_type_evidence.md` records the evidence, the rules applied and what is still unknown. Never label a (season, game type) pair without checking the data and getting the owner's sign-off; unverified pairs stay `unknown type N`.
- Season 20042005 has no season facts and no played games. That is expected, not an error.
- Teams: `dim_teams` has one row per team identity, with the NHL's `franchise_id` and our `lineage_id`. They are equal unless `dbt/seeds/team_lineage_overrides.csv` says otherwise; an override needs an independent source and the owner's approval. Utah is deliberately kept as the NHL's separate franchise.
- Era differences (ties, shootouts, thin preseason, non-NHL opponents, 1917-18) are recorded in `docs/data_coverage.md`. Keep it up to date when something new is found.
- `fct_games` holds types 1, 2 and 3 only. Special events stay in staging.

## Data checks (dbt/tests)
- Each rule is written once in `dbt/models/checks/check_failures.sql`. The files in `dbt/tests/` are thin: one check each, minus documented exceptions.
- Never hardcode a count. Compare against `stg_nhl_stats__seasons` so the same check works for every season.
- Count and completeness checks apply only to finished seasons (`checks.season_status`): the NHL's planned `season_end_date` has passed AND the weekly schedule has no regular-season or playoff game still scheduled.
- A season in progress: checks on recent games use a two-day lag (`game_date <= current_date - 2`), so games that have just ended or are still running do not fail. Postponed, suspended and cancelled games are listed in `checks.season_in_progress_notes`, which never fails the build. Every scheduled regular-season game must already be in the game list.
- Checks depend on the date the build runs, so the same data can pass one day and fail the next (for example a game postponed two days ago with no new date). Rerun before investigating.
- Regular-season games must equal `total_regular_season_games`; played playoff games must equal `total_playoff_games`.
- Every finished season must be balanced (total games x 2 = teams x games per team). In a balanced season every team must have `scheduled_games_per_team` games.
- Level scores are allowed only where `is_ties_in_use` is true.
- The weekly schedule and the game list must agree on finished regular-season and playoff games, teams and scores.
- Never loosen a check to make history pass. A legitimate difference becomes a row in `dbt/seeds/check_exceptions.csv`, shown to the owner with its evidence and approved first. `assert_no_stale_exceptions` fails if an exception stops being needed.
- Do not assert a cause without a source. An exception's `reason`, and anything in `docs/data_coverage.md`, says "unexplained" plus what was observed unless a source confirms the cause.
- Prove every new or changed check can fail, on a throwaway local copy of the data, never on the real tables.

## Commands
- Ingest one season: `uv run python -m ingest.schedule --season 20252026`
- Ingest many seasons, newest first, resumable: `uv run python -m ingest.backfill --from 20242025 --to 19171918`
- Ingest skater season totals, many seasons, resumable: `uv run python -m ingest.backfill --job skaters --from 20262027 --to 19171918`
- Ingest per-game skater stats, many seasons, resumable: `uv run python -m ingest.backfill --job skater_games --from 20252026 --to 19171918`; nightly, the last game dates: `uv run python -m ingest.skater_games --season 20262027 --recent-days 3`
- Ingest team and franchise lists: `uv run python -m ingest.teams`
- Ingest play-by-play shots, hits, penalties and play events (full files kept on the laptop, outside the repo), one season: `uv run python -m ingest.play_by_play --season 20252026`; many seasons, resumable: `uv run python -m ingest.backfill --job play_by_play --from 20252026 --to 19171918`; nightly on GitHub, new games plus the last 3 days': `uv run python -m ingest.play_by_play --season 20262027 --recent-days 3`; play events of games already on disk, no downloads: `uv run python -m ingest.play_by_play --season 20252026 --plays-from-files`; after a laptop load, `uv run dbt build --project-dir dbt --profiles-dir dbt --select tag:play_by_play`
- Ingest per-game team stats (power play, penalty kill, penalties, shots), many seasons, resumable: `uv run python -m ingest.backfill --job team_games --from 20262027 --to 19171918`; nightly: `uv run python -m ingest.team_games --season 20262027 --recent-days 3`
- Ingest shifts (2010-11 onward; full charts kept on the laptop, outside the repo, `NHL_SHIFTS_DIR`, default `~/nhl-data-files/shifts`), many seasons, resumable: `uv run python -m ingest.backfill --job shifts --from 20262027 --to 20102011`; nightly: `uv run python -m ingest.shifts --season 20262027 --recent-days 3`; after a laptop load, `uv run dbt build --project-dir dbt --profiles-dir dbt --select tag:shifts`; restore a season's
  shifts from the laptop files: `uv run python -m ingest.shifts --season 20152016 --restore`; yearly, keep only the season
  in progress in raw (dry run unless `--apply`): `uv run python -m ingest.prune_shifts --keep 20262027`
- Ingest shootout totals per skater (2005-06 onward), many seasons, resumable: `uv run python -m ingest.backfill --job shootouts --from 20262027 --to 20052006`; nightly: `uv run python -m ingest.shootouts --season 20262027`
- Ingest player pages (every player's seasons in every league; full pages kept on the laptop, outside the repo): `uv run python -m ingest.player_pages` (resumable; `--limit 50` for a trial), then `uv run dbt build --project-dir dbt --profiles-dir dbt --select stg_nhl_web__player_season_totals+ tag:player_pages`
- Ingest standings (each team's conference and division), many seasons, resumable: `uv run python -m ingest.backfill --job standings --from 20262027 --to 19171918`; nightly: `uv run python -m ingest.standings --season 20262027`
- Ingest records lists (players, draft, awards, playoff series) and standings rules: `uv run python -m ingest.records`, then rebuild the records tables and their checks: `uv run dbt build --project-dir dbt --profiles-dir dbt --select tag:records+`
- Refresh GeoNames (birthplace coordinates), then rebuild: `uv run python -m ingest.geonames`, then `uv run dbt build --project-dir dbt --profiles-dir dbt --select canada_province_codes birthplace_successor_countries birthplace_manual_fixes tag:geonames+`
- Publish the MotherDuck guide from `docs/motherduck_guide.md`: `uv run python -m analyst.publish_guide` (`--dry-run` first; refused over 16,000 characters). The Claude.ai Project reads it from MotherDuck (`analyst/claude_project_instructions.md`)
- Render a story carousel (facts re-checked first; mixed mode unless `--mode light|dark`):
  `uv run python -m instagram.carousel render carousels/<name>.yml`; facts only: `uv run python -m instagram.carousel check carousels/<name>.yml`
- Find a free-licence player photo on Wikimedia Commons: `uv run python -m instagram.photos search "<player>"`, then `download "File:..."` (saved in the git-ignored `assets/nhl/photos/`); a cut-out photo needs `uv run --group photos ...` to render
- Render a race Reel (facts re-checked first): `uv run python -m instagram.race render reels/<name>.yml`
- Rebuild the advanced stats (Corsi, Fenwick, PDO, per-60 rates, our xG model; nightly, `int_shot_geometry` and `fct_shot_xg` add only new games, and every shot is scored again when the goal rates change): `uv run dbt build --project-dir dbt --profiles-dir dbt --select tag:advanced assert_xg_calibrated`
- Python tests: `uv run pytest`
- Transform: `uv run dbt build --project-dir dbt --profiles-dir dbt`
- Nightly transform (all tables and the data checks): `uv run dbt build --project-dir dbt --profiles-dir dbt --select config.materialized:table config.materialized:incremental test_type:singular --exclude tag:records tag:geonames tag:player_pages --indirect-selection empty --no-populate-cache`
