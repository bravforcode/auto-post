@echo off
echo REFUSED: this legacy PostgreSQL launcher is disabled because it cannot prove a disposable database.
echo Use scripts\local_pilot.py serve for isolated SQLite, or provide a separately reviewed disposable launcher.
exit /b 2
