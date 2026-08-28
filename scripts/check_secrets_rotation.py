"""Pre-deploy secret-age check.

Production secrets have a finite rotation window:
- OPENAI_API_KEY       : 90 days
- ANTHROPIC_API_KEY    : 90 days
- JWT_SECRET           : 90 days
- META_PAGE_TOKEN      : 60 days
- YOUTUBE_REFRESH_TOKEN: 365 days
- TIKTOK_ACCESS_TOKEN  : 60 days
- R2_ACCESS_KEY_ID     : 90 days
- R2_SECRET_ACCESS_KEY : 90 days
- POSTGRES_PASSWORD    : 180 days

When any secret ages past its window, the app should warn in its
/metrics output and (eventually) refuse to boot. This script is the
operator-friendly version: reads `git log` of the deployment file
that committed each secret (or the manifest file the secret is in),
compares the commit date to today, and prints a table. Run as a
cron job, it produces a daily Slack-friendly summary.

For this scaffold we don't have per-secret git markers (secrets are
env vars, not committed). The script accepts --last-rotated JSON
mapping (env var name -> ISO date) and reads the operator's
DEPLOY_SECRETS_FILE path. This decouples it from the deployment
mechanism.

Tests verify the age math + table output. We don't need an actual
secret store to run them.
"""
import argparse
import datetime as _dt
import json
import sys


# Days between rotations per secret. Anything older -> WARN.
ROTATION_WINDOWS_DAYS = {
    "OPENAI_API_KEY":        90,
    "ANTHROPIC_API_KEY":     90,
    "JWT_SECRET":            90,
    "META_PAGE_TOKEN":       60,
    "YOUTUBE_REFRESH_TOKEN": 365,
    "TIKTOK_ACCESS_TOKEN":   60,
    "R2_ACCESS_KEY_ID":      90,
    "R2_SECRET_ACCESS_KEY":  90,
    "POSTGRES_PASSWORD":     180,
}


def age_days(rotated_at: _dt.date, today: _dt.date | None = None) -> int:
    """Whole days between two dates. `today` defaults to today (UTC)."""
    if today is None:
        today = _dt.datetime.now(_dt.timezone.utc).date()
    return (today - rotated_at).days


def status_for(rotated_at: _dt.date, window: int, today: _dt.date | None = None) -> str:
    """ok / warn / overdue based on the rotation window."""
    days = age_days(rotated_at, today)
    if days >= window:
        return "OVERDUE"
    if days >= window * 0.8:
        return "WARN"
    return "ok"


def check_secrets(rotated: dict[str, str], today: _dt.date | None = None) -> list[dict]:
    """Return a status row per secret.

    Args:
        rotated: {secret_name: "YYYY-MM-DD"} mapping
        today:   override "today" for deterministic tests
    """
    today = today or _dt.datetime.now(_dt.timezone.utc).date()
    rows = []
    for name, iso in sorted(rotated.items()):
        try:
            rotated_at = _dt.date.fromisoformat(iso)
        except ValueError:
            rows.append({
                "secret": name, "rotated_at": iso, "age_days": -1,
                "window": ROTATION_WINDOWS_DAYS.get(name, 90),
                "status": "BAD_DATE",
            })
            continue
        window = ROTATION_WINDOWS_DAYS.get(name, 90)
        rows.append({
            "secret": name,
            "rotated_at": iso,
            "age_days": age_days(rotated_at, today),
            "window": window,
            "status": status_for(rotated_at, window, today),
        })
    return rows


def render_markdown(rows: list[dict]) -> str:
    """Render the status table as markdown for Slack/GitHub."""
    if not rows:
        return "_no secrets tracked_\n"
    header = "| secret | rotated_at | age (days) | window | status |\n"
    sep    = "|---|---|---|---|---|\n"
    body = ""
    for r in rows:
        body += f"| {r['secret']} | {r['rotated_at']} | {r['age_days']} | {r['window']} | {r['status']} |\n"
    return header + sep + body


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Check secret rotation age against the policy in the runbook."
    )
    parser.add_argument(
        "--rotated",
        required=True,
        help="Path to JSON file mapping secret name -> ISO date rotated",
    )
    parser.add_argument(
        "--today",
        default=None,
        help="Override today's date (YYYY-MM-DD). For tests.",
    )
    parser.add_argument(
        "--fail-on-overdue",
        action="store_true",
        help="Exit 1 if any secret is OVERDUE. Useful as a cron gate.",
    )
    args = parser.parse_args(argv)

    try:
        with open(args.rotated) as f:
            rotated = json.load(f)
    except FileNotFoundError:
        print(f"ERROR: rotated-manifest {args.rotated} not found", file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(f"ERROR: rotated-manifest is not valid JSON: {exc}", file=sys.stderr)
        return 2

    today = _dt.date.fromisoformat(args.today) if args.today else None
    rows = check_secrets(rotated, today)
    print(render_markdown(rows), end="")

    if args.fail_on_overdue and any(r["status"] == "OVERDUE" for r in rows):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
