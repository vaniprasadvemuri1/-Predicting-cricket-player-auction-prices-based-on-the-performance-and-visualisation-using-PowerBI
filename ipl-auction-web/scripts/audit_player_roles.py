"""
Audit all 150 web_player_stats rows for realistic roles vs bowling style.

Usage:
    py -3 scripts/audit_player_roles.py
    py -3 scripts/audit_player_roles.py --sync   # also run sync_player_realism.py
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import text  # noqa: E402

from app import engine, get_player_style  # noqa: E402
import player_valuation as pv  # noqa: E402
import player_identity_registry as pir  # noqa: E402
import player_role_registry as prr  # noqa: E402


def audit():
    with engine.connect() as conn:
        rows = conn.execute(
            text("""
                SELECT w.player_name, w.matches_played, w.total_runs, w.total_wickets,
                       w.career_economy, p.bowl_style
                FROM web_player_stats w
                LEFT JOIN players p ON p.player_name = w.player_name
                ORDER BY w.player_name
            """)
        ).fetchall()

    flags = []
    for r in rows:
        name = r[0]
        bat_s, bowl_s = get_player_style(name)
        audit_data = {
            "matches": int(r[1] or 0),
            "runs": int(r[2] or 0),
            "wickets": int(r[3] or 0),
            "economy": float(r[4] or 0),
            "player_name": name,
            "bat_style_short": bat_s,
            "bowl_style_short": bowl_s,
        }
        prof = pv.tri_pass_player_profile(audit_data, bat_s, bowl_s)
        role = prof["role_label"]
        db_bowl = r[5] or ""

        issues = []
        at = prr.auction_type(name)
        if "spinner" in role.lower() and bowl_s == "Pacer":
            issues.append("spin-role+pace-style")
        if (r[5] or "").lower().strip() == pir.SUSPECT_DB_SPIN_STYLE and name not in pir.KNOWN_SPECIALIST_SPINNERS:
            if name not in pir.STYLE_OVERRIDES:
                issues.append("suspect-db-spin")
        if (
            prof["archetype"] == "bowler"
            and int(r[2] or 0) < 60
            and int(r[3] or 0) < 8
            and at != "BOWL"
        ):
            if (
                name not in pir.KNOWN_SPECIALIST_SPINNERS
                and name not in prr.BOWLING_PROFILE_BATTERS
            ):
                issues.append("bowler-archetype-low-bat")

        if at == "BOWL" and prof["archetype"] != "bowler" and int(r[3] or 0) >= 10:
            if name not in prr.BOWLING_PROFILE_BATTERS:
                issues.append("auction-BOWL-not-bowler-archetype")
        if at == "BAT" and prof["archetype"] == "bowler" and int(r[2] or 0) >= 500:
            issues.append("auction-BAT-labeled-bowler")
        if "spinner" in role.lower() and bowl_s == "Pacer":
            issues.append("spin-role-pace-style")

        if issues:
            flags.append((name, role, bowl_s, db_bowl, prof["archetype"], issues))

    report_path = ROOT / "scripts" / "role_audit_report.txt"
    report_lines = ["player|auction_type|archetype|role|bat|bowl|db_bowl|runs|wickets"]
    for r in rows:
        name = r[0]
        bat_s, bowl_s = get_player_style(name)
        audit_data = {
            "matches": int(r[1] or 0),
            "runs": int(r[2] or 0),
            "wickets": int(r[3] or 0),
            "economy": float(r[4] or 0),
            "player_name": name,
            "bat_style_short": bat_s,
            "bowl_style_short": bowl_s,
        }
        prof = pv.tri_pass_player_profile(audit_data, bat_s, bowl_s)
        report_lines.append(
            "|".join(
                [
                    name,
                    prr.auction_type(name),
                    prof["archetype"],
                    prof["role_label"],
                    bat_s,
                    bowl_s,
                    (r[5] or "")[:40],
                    str(int(r[2] or 0)),
                    str(int(r[3] or 0)),
                ]
            )
        )
    report_path.write_text("\n".join(report_lines), encoding="utf-8")

    print(f"Audited {len(rows)} players — {len(flags)} flagged")
    print(f"Full report: {report_path}\n")
    for name, role, bowl_s, db_bowl, arch, issues in flags:
        print(f"  {name}")
        print(f"    role={role} | style={bowl_s} | db={db_bowl} | archetype={arch}")
        print(f"    issues: {', '.join(issues)}\n")

    return len(flags)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sync", action="store_true", help="Run sync_player_realism after audit")
    args = parser.parse_args()
    n = audit()
    if args.sync:
        import scripts.sync_player_realism as sync  # noqa: WPS433

        sync.main()
        print("\n--- Re-audit after sync ---\n")
        audit()
    return 0 if n == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
