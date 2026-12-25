"""Limits that slow password guessing and cap how many model runs one day can start."""

import ipaddress
import os
import time
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, Request

from backend.database import connect

MAX_FAILED_LOGINS = 10
LOCK_SECONDS = 15 * 60


def client_address(request: Request) -> str:
    """The caller's address. Forwarded headers are trusted only on Vercel, which sets them itself."""
    address = request.client.host if request.client else "unknown"
    if os.environ.get("VERCEL"):
        address = request.headers.get("x-real-ip") or address
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return address
    # One IPv6 customer usually controls a whole /64, so count it as one caller.
    return str(ipaddress.ip_network((parsed, 64), strict=False)) if parsed.version == 6 else address


def check_login_allowed(client: str) -> None:
    with connect() as db:
        failures = db.execute(
            "SELECT count(*) FROM login_failures WHERE client=%s AND failed_at>%s",
            (client, time.time() - LOCK_SECONDS),
        ).fetchone()[0]
    if failures >= MAX_FAILED_LOGINS:
        raise HTTPException(
            429,
            "Too many failed sign-ins. Wait 15 minutes and try again.",
            headers={"Retry-After": str(LOCK_SECONDS)},
        )


def record_failed_login(client: str) -> None:
    now = time.time()
    with connect() as db:
        db.execute("DELETE FROM login_failures WHERE failed_at<=%s", (now - LOCK_SECONDS,))
        db.execute("INSERT INTO login_failures(client,failed_at) VALUES(%s,%s)", (client, now))


def check_daily_reviews(db) -> None:
    """Uploads and corrections each start a paid model run, so both count."""
    limit = int(os.environ.get("DEAL_DAILY_REVIEWS") or 50)
    since = (datetime.now(UTC) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    if db.execute("SELECT count(*) FROM reviews WHERE created>%s", (since,)).fetchone()[0] >= limit:
        raise HTTPException(429, f"The limit of {limit} reviews in 24 hours is reached. Try again later.")
