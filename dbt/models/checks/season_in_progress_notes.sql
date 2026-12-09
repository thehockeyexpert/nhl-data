-- Games in a season that is not finished yet that need a human eye but are not failures:
-- postponed, suspended or cancelled games, past games not final yet (still inside the
-- two-day lag the checks allow), and finished games the game list cross-check could not compare
-- because the newest stored game list is too old (decided 2026-12-09). Nothing here fails the build.

with game_list_compared_until as (

    -- The same cut-off as check schedule_and_game_list_agree in check_failures.
    select season, max(loaded_at)::date as stored_on, least(current_date, max(loaded_at)::date) - 2 as compared_until
    from {{ ref('stg_nhl_stats__games') }}
    group by season

)

select
    games.season,
    games.game_id,
    games.game_date,
    games.away_team_abbrev,
    games.home_team_abbrev,
    games.game_state,
    games.game_schedule_state,
    case
        when games.game_schedule_state = 'PPD' then 'postponed'
        when games.game_schedule_state = 'SUSP' then 'suspended'
        when games.game_schedule_state = 'CNCL' then 'cancelled'
        else 'dated before today, not final yet'
    end as note
from {{ ref('stg_nhl_web__schedule_games') }} as games
inner join {{ ref('season_status') }} as season_status on season_status.season = games.season
where not season_status.is_finished
  and games.game_type in (1, 2, 3)
  and (
      games.game_schedule_state in ('PPD', 'SUSP', 'CNCL')
      or (games.game_date < current_date and not games.is_final)
  )

union all

select
    games.season,
    games.game_id,
    games.game_date,
    games.away_team_abbrev,
    games.home_team_abbrev,
    games.game_state,
    games.game_schedule_state,
    'not cross-checked: the newest game list was stored on ' || compared.stored_on as note
from {{ ref('stg_nhl_web__schedule_games') }} as games
inner join {{ ref('season_status') }} as season_status on season_status.season = games.season
inner join game_list_compared_until as compared on compared.season = games.season
where not season_status.is_finished
  and games.game_type in (2, 3)
  and games.is_final
  and games.game_date > compared.compared_until
  and games.game_date <= current_date - 2
