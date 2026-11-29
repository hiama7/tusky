-- A database login for the AI service that can read the ML data and write only its own
-- two tables. Run it once as the database owner, after `npm run db:migrate`:
--
--   psql "<owner's address>" -v password="'<a long random password>'" -f ai-service/sql/roles.sql
--
-- then point the service at it with ML_DATABASE_URL=postgres://tusky_ai:<password>@host:port/db.
-- Run it again after a migration adds tables the service must read.

create role tusky_ai login password :password;

grant usage on schema public to tusky_ai;
grant select on sports, competitions, teams, players, venues, matches, match_lineups,
                cricket_innings, deliveries, predictions to tusky_ai;
grant select, insert, update, delete on ai_analyses to tusky_ai;
grant select, insert on ai_analysis_logs to tusky_ai;
grant usage on sequence ai_analyses_id_seq, ai_analysis_logs_id_seq to tusky_ai;
