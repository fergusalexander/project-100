#!/usr/bin/env python3
"""Sync Garmin Connect activities and personal records into Supabase.

Setup (once):
    pip install garminconnect requests
    export SUPABASE_URL="https://kobiepbwuhhglduorxme.supabase.co"
    export SUPABASE_SERVICE_KEY="<service_role key from Supabase > Project Settings > API>"
    python3 garmin_sync.py --full        # first run: whole history
Then, any time:
    python3 garmin_sync.py               # last 30 days + refresh personal records

Garmin login: on the first run you're prompted in this terminal for your email, password
(and an MFA code if enabled). Only session tokens are cached in ~/.garmin_tokens, so you
don't need to type them again, and they never go into the repo or the web page.
This uses the unofficial garminconnect library, so Garmin changes can occasionally break it.
"""
import argparse
import getpass
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import requests
from garminconnect import Garmin

TOKENS = Path(os.environ.get("GARMIN_TOKENS", "~/.garmin_tokens")).expanduser()
SUPA_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPA_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "").strip().strip("'\"")


def garmin_login() -> Garmin:
    # Cached tokens first; otherwise log in once in this terminal and let the library save them.
    try:
        g = Garmin()
        g.login(str(TOKENS))
        return g
    except Exception:
        print("No valid cached Garmin session, logging in.")
        email = input("Garmin email: ").strip()
        password = getpass.getpass("Garmin password: ")
        g = Garmin(email, password, prompt_mfa=lambda: input("Garmin MFA code: ").strip())
        g.login(str(TOKENS))  # passing the path makes the library cache tokens there
        return g


def upsert(table: str, rows: list, conflict: str) -> None:
    if not rows:
        return
    headers = {
        "apikey": SUPA_KEY,
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    if not SUPA_KEY.startswith("sb_"):  # legacy service_role keys are JWTs; new sb_secret_ keys are not
        headers["Authorization"] = f"Bearer {SUPA_KEY}"
    for i in range(0, len(rows), 200):
        r = requests.post(f"{SUPA_URL}/rest/v1/{table}?on_conflict={conflict}",
                          json=rows[i:i + 200], headers=headers, timeout=60)
        if not r.ok:
            sys.exit(f"Supabase error on {table}: {r.status_code} {r.text}")


def activity_row(a: dict) -> dict:
    event = (a.get("eventType") or {}).get("typeKey")
    row = {
        "activity_id": a["activityId"],
        "name": a.get("activityName"),
        "sport": (a.get("activityType") or {}).get("typeKey"),
        "start_time": (a.get("startTimeGMT") or "").replace(" ", "T") + "Z" if a.get("startTimeGMT") else None,
        "distance_m": a.get("distance"),
        "duration_s": a.get("duration"),
        "avg_hr": int(a["averageHR"]) if a.get("averageHR") else None,
        "max_hr": int(a["maxHR"]) if a.get("maxHR") else None,
        "elevation_m": a.get("elevationGain"),
        "calories": int(a["calories"]) if a.get("calories") else None,
        "location": a.get("locationName"),
        "event_type": event,
    }
    if event == "race":
        row["is_race"] = True  # only ever set True here, so a hand-edited is_race is never overwritten
    return row


def fetch_activities(g: Garmin, full: bool) -> list:
    out, start, page = [], 0, 100
    cutoff = None if full else (date.today() - timedelta(days=30)).isoformat()
    while True:
        batch = g.get_activities(start, page)
        if not batch:
            break
        for a in batch:
            if cutoff and (a.get("startTimeLocal") or "")[:10] < cutoff:
                return out
            out.append(a)
        start += page
        print(f"  fetched {len(out)} activities…")
    return out


def dig(d, *path):
    for k in path:
        if isinstance(d, list):
            d = d[0] if d else None
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def safe(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None


def daily_row(g: Garmin, day: str) -> dict:
    """Every call is optional: Garmin returns nothing for days the watch wasn't worn."""
    stats = safe(g.get_stats, day) or {}
    sleep = safe(g.get_sleep_data, day) or {}
    hrv = safe(g.get_hrv_data, day) or {}
    ready = safe(g.get_training_readiness, day)
    row = {
        "day": day,
        "resting_hr": stats.get("restingHeartRate"),
        "hrv_avg": dig(hrv, "hrvSummary", "lastNightAvg"),
        "hrv_weekly_avg": dig(hrv, "hrvSummary", "weeklyAvg"),
        "hrv_status": dig(hrv, "hrvSummary", "status"),
        "sleep_s": dig(sleep, "dailySleepDTO", "sleepTimeSeconds"),
        "sleep_score": dig(sleep, "dailySleepDTO", "sleepScores", "overall", "value"),
        "body_battery_high": stats.get("bodyBatteryHighestValue"),
        "body_battery_low": stats.get("bodyBatteryLowestValue"),
        "stress_avg": stats.get("averageStressLevel"),
        "steps": stats.get("totalSteps"),
        "training_readiness": dig(ready, "score"),
    }
    row["raw"] = {"stats_keys": sorted(stats.keys())[:60]} if stats else None
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="fetch entire history instead of the last 30 days")
    ap.add_argument("--daily-days", type=int, default=None,
                    help="days of recovery stats to pull (default 30, or 180 with --full). Each day is ~4 API calls.")
    args = ap.parse_args()
    if not SUPA_URL or not SUPA_KEY:
        sys.exit("Set SUPABASE_URL and SUPABASE_SERVICE_KEY first (see the top of this file).")
    if SUPA_KEY.startswith("sb_publishable_") or "paste" in SUPA_KEY.lower():
        sys.exit("SUPABASE_SERVICE_KEY must be the secret / service_role key, not the publishable key or the placeholder.")

    g = garmin_login()

    acts = fetch_activities(g, args.full)
    # rows with and without is_race go in separate batches so PostgREST never nulls the column
    rows = [activity_row(a) for a in acts]
    upsert("garmin_activities", [r for r in rows if "is_race" in r], "activity_id")
    upsert("garmin_activities", [r for r in rows if "is_race" not in r], "activity_id")
    print(f"Synced {len(rows)} activities ({sum('is_race' in r for r in rows)} flagged as races).")

    n_days = args.daily_days or (180 if args.full else 30)
    print(f"Fetching {n_days} days of recovery stats…")
    daily = []
    for i in range(n_days):
        day = (date.today() - timedelta(days=i)).isoformat()
        row = daily_row(g, day)
        if any(v is not None for k, v in row.items() if k not in ("day", "raw")):
            daily.append(row)
        time.sleep(0.3)  # be polite to Garmin
    upsert("garmin_daily", daily, "day")
    print(f"Synced {len(daily)} days of recovery data.")

    try:
        recs = g.get_personal_record() or []
        if isinstance(recs, dict):
            recs = recs.get("personalRecords") or recs.get("records") or []
        # typeIds 1-7 are running records; other sports reuse the same ids, so keep running only
        recs = [r for r in recs if r.get("activityType") in (None, "running")]
        rec_rows = [{
            "type_id": r["typeId"],
            "value": r.get("value"),
            "activity_id": r.get("activityId"),
            "achieved_at": (r.get("prStartTimeGmtFormatted") or r.get("prStartTimeGmt") or None),
            "raw": r,
        } for r in recs if "typeId" in r]
        upsert("garmin_records", rec_rows, "type_id")
        print(f"Synced {len(rec_rows)} personal records.")
    except Exception as e:  # records endpoint is the flakiest part of the library
        print(f"Skipped personal records ({e}). The dashboard will compute PBs from activities instead.")


if __name__ == "__main__":
    main()
