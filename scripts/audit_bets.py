"""Audit real betting history for wins that luck cannot explain.

    python scripts/audit_bets.py            # last 30 days, both resources
    python scripts/audit_bets.py --days 90 --min-bets 20

Reads the same database as the bot (DATABASE_URL / local sqlite). Read-only: it changes nothing.
z = standard deviations above what each game's known odds predict. Luck alone rarely passes 3.
"""
import argparse
import os
import sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, root)
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(root, ".env"), override=True)
except Exception:
    pass
from app.database import get_db_connection
from app import watch

ap = argparse.ArgumentParser()
ap.add_argument("--days", type=int, default=30)
ap.add_argument("--min-bets", type=int, default=watch.MIN_BETS_WATCH)
ap.add_argument("--top", type=int, default=15)
a = ap.parse_args()
conn = get_db_connection()
try:
    for res in ("pearls", "tickets"):
        rows = watch.analyze(conn, res, a.days, a.min_bets)
        print(f"\n== {res.upper()}  last {a.days} days, players with >= {a.min_bets} bets: {len(rows)}")
        print(f"{'telegram_id':>12} {'name':<16} {'bets':>5} {'RTP%':>6} {'z':>6} {'z_big':>6} {'profit':>10}  verdict")
        for r in rows[:a.top]:
            print(f"{r['telegram_id']:>12} {str(r['name'])[:16]:<16} {r['bets']:>5} {r['rtp']:>6} {r['z']:>6} {r['z_high']:>6} {r['profit']:>10.0f}  {watch.verdict(r)}")
        for k in watch.skill_winners(conn, res, a.days):
            print(f"  skill-game winner: {k['telegram_id']} {str(k['name'])[:14]} wins {k['win_rate']}% of {k['games']} {k['game']} games vs AI, profit {k['profit']:.0f}  <- possible solver bot")
finally:
    conn.close()
