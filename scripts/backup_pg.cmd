@echo off
REM pg_dump helper for auto-post.
REM Usage:
REM   backup_pg.cmd                  -> dumps auto_post to %TEMP%\autopost-backups\<date>.sql.gz
REM   BACKUP_OUT_DIR=C:\path  backup_pg.cmd  -> custom output dir
REM   BACKUP_DBNAME=other        backup_pg.cmd  -> custom DB name
REM
REM Honours the POSTGRES_HOST_PORT env var the rest of the project
REM uses (default 5433) so this script works in the standalone
REM compose stack.  We deliberately do NOT call docker exec here:
REM the dump is a native pg_dump, so it works whether PG is in a
REM container, on the host, or remote (as long as PGPASSWORD is set
REM or ~/.pgpass is configured).

setlocal ENABLEDELAYEDEXPANSION

if not defined POSTGRES_HOST_PORT set POSTGRES_HOST_PORT=5433
if not defined BACKUP_OUT_DIR set "BACKUP_OUT_DIR=%TEMP%\autopost-backups"
if not defined BACKUP_DBNAME set BACKUP_DBNAME=auto_post
if not defined PGPASSWORD set PGPASSWORD=auto_post

REM Pick the host the running Postgres is on.  When
REM POSTGRES_HOST_PORT != 5432 we assume the docker container is
REM bound to 127.0.0.1:<port>; otherwise the default 5432 is local.
if "%POSTGRES_HOST_PORT%"=="5432" (
  set "PGHOST=localhost"
) else (
  set "PGHOST=localhost"
)

set "PGPORT=%POSTGRES_HOST_PORT%"
set "PGUSER=auto_post"
set "PGDBNAME=%BACKUP_DBNAME%"

if not exist "%BACKUP_OUT_DIR%" mkdir "%BACKUP_OUT_DIR%"

REM Timestamp suffix sorts newest-first; the test suite picks the
REM latest file via glob.
for /f "delims=" %%i in ('powershell -NoLogo -NoProfile -Command "Get-Date -Format yyyy-MM-dd_HHmmss"') do set "STAMP=%%i"

set "OUTFILE=%BACKUP_OUT_DIR%\%BACKUP_DBNAME%_%STAMP%.sql.gz"

echo Backing up %PGDBNAME%@%PGHOST%:%PGPORT% -> %OUTFILE%

pg_dump -h %PGHOST% -p %PGPORT% -U %PGUSER% -d %PGDBNAME% --no-owner --no-privileges | gzip > "%OUTFILE%"
if errorlevel 1 (
  echo pg_dump failed with errorlevel %errorlevel%
  exit /b 1
)

echo Wrote %OUTFILE%
exit /b 0
