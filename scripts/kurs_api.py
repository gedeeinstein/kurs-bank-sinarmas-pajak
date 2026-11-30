#!/usr/bin/env python3
"""API kurs sendiri: scrape -> SQLite -> endpoint JSON.

  python3 kurs_api.py update [--force]          # scrape & simpan ke DB (cocok untuk cron)
  python3 kurs_api.py serve --port 8000         # jalankan API (+ refresh otomatis tiap N jam)
  gunicorn -w 2 kurs_api:app                    # alternatif produksi (refresh lewat cron)

Endpoint:
  GET /health
  GET /daily?codes=USD,EUR              kurs Bank Sinarmas terbaru
  GET /daily/<code>                     satu mata uang
  GET /daily/<code>/history?limit=30    riwayat
  GET /pajak?date=YYYY-MM-DD&codes=...  kurs pajak (default: yang berlaku hari ini)
  GET /pajak/<code>?date=YYYY-MM-DD
"""
import argparse
import os
import sqlite3
import threading
import time
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
from flask import Flask, jsonify, request

import kurs

DB_PATH = os.environ.get("KURS_DB", str(Path(__file__).resolve().parent / "kurs.db"))
WIB = timezone(timedelta(hours=7))

SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_rates (
    code        TEXT NOT NULL,
    updated_at  TEXT NOT NULL,      -- waktu update dari Sinarmas (ISO, WIB)
    beli        REAL NOT NULL,
    jual        REAL NOT NULL,
    fetched_at  TEXT NOT NULL,
    PRIMARY KEY (code, updated_at)
);
CREATE TABLE IF NOT EXISTS pajak_rates (
    code        TEXT NOT NULL,
    valid_from  TEXT NOT NULL,      -- YYYY-MM-DD
    valid_to    TEXT NOT NULL,
    kmk         TEXT,
    rate        REAL NOT NULL,      -- rupiah per 1 unit (JPY sudah dibagi 100)
    fetched_at  TEXT NOT NULL,
    PRIMARY KEY (code, valid_from)
);
CREATE INDEX IF NOT EXISTS idx_pajak_valid ON pajak_rates (valid_from, valid_to);
"""


def db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with closing(db()) as conn, conn:
        conn.executescript(SCHEMA)


def now_iso():
    return datetime.now(WIB).isoformat(timespec="seconds")


# ---------- simpan ke DB ----------

def save_daily(data):
    if not isinstance(data, dict) or not isinstance(data.get("rates"), dict):
        raise RuntimeError("Data kurs harian tidak lengkap")
    if not data["rates"]:
        raise RuntimeError("Tidak ada kurs harian yang terbaca")
    fetched = now_iso()
    updated_at = data.get("updated_at") or fetched
    with closing(db()) as conn, conn:
        conn.executemany(
            "INSERT OR REPLACE INTO daily_rates VALUES (?,?,?,?,?)",
            [(c, updated_at, r["beli"], r["jual"], fetched) for c, r in data["rates"].items()],
        )
    return len(data["rates"])


def save_pajak(data):
    if not isinstance(data, dict):
        raise RuntimeError("Data kurs pajak tidak lengkap")
    if not (data.get("valid_from") and data.get("valid_to")):
        raise RuntimeError("Periode berlaku KMK tidak terbaca, data tidak disimpan")
    if not isinstance(data.get("rates"), dict) or not data["rates"]:
        raise RuntimeError("Tidak ada kurs pajak yang terbaca")
    fetched = now_iso()
    with closing(db()) as conn, conn:
        conn.executemany(
            "INSERT OR REPLACE INTO pajak_rates VALUES (?,?,?,?,?,?)",
            [(c, data["valid_from"], data["valid_to"], data.get("kmk"), v, fetched)
             for c, v in data["rates"].items()],
        )
    return len(data["rates"])


def update(force=False):
    """Scrape kedua sumber, simpan ke DB. Satu sumber gagal tidak menggagalkan yang lain."""
    report = {}
    jobs = (
        ("daily", lambda: save_daily(kurs.get_daily(use_cache=not force))),
        ("pajak", lambda: save_pajak(kurs.get_pajak(date=today().isoformat(), use_cache=not force))),
    )
    for name, job in jobs:
        try:
            report[name] = {"saved": job()}
        except (AttributeError, requests.RequestException, RuntimeError, ValueError) as e:
            report[name] = {"error": str(e)}
    return report


def today():
    return datetime.now(WIB).date()


def refresher(interval_hours):
    while True:
        print("[refresh]", update(), flush=True)
        time.sleep(interval_hours * 3600)


# ---------- query ----------

def parse_codes(raw):
    return [c.strip().upper() for c in raw.split(",") if c.strip()] if raw else []


def pajak_rows(d, codes):
    """Kurs pajak yang berlaku pada tanggal d. Kalau belum ada di DB, ambil dari Kemenkeu."""
    def query():
        sql = "SELECT code, rate, kmk, valid_from, valid_to FROM pajak_rates WHERE valid_from<=? AND valid_to>=?"
        args = [d, d]
        if codes:
            sql += f" AND code IN ({','.join('?' * len(codes))})"
            args += codes
        with closing(db()) as conn:
            return [dict(r) for r in conn.execute(sql + " ORDER BY code", args)]

    rows = query()
    if not rows:
        save_pajak(kurs.get_pajak(date=d))
        rows = query()
    return rows


# ---------- Flask ----------

def create_app():
    init_db()
    app = Flask(__name__)
    app.json.sort_keys = False

    @app.errorhandler(requests.RequestException)
    def upstream_down(e):
        return jsonify(error="sumber data tidak bisa diakses", detail=str(e)), 502

    @app.errorhandler(RuntimeError)
    def upstream_bad(e):
        return jsonify(error=str(e)), 502

    @app.get("/")
    def index():
        return jsonify(endpoints=["/health", "/daily", "/daily/<code>", "/daily/<code>/history",
                                  "/pajak", "/pajak/<code>"])

    @app.get("/health")
    def health():
        with closing(db()) as conn:
            d = conn.execute("SELECT MAX(fetched_at) t FROM daily_rates").fetchone()["t"]
            p = conn.execute("SELECT MAX(fetched_at) t FROM pajak_rates").fetchone()["t"]
        return jsonify(status="ok", daily_last_fetch=d, pajak_last_fetch=p)

    def latest_daily(codes):
        sql = """SELECT code, beli, jual, updated_at, fetched_at FROM daily_rates r
                 WHERE updated_at = (SELECT MAX(updated_at) FROM daily_rates WHERE code = r.code)"""
        args = []
        if codes:
            sql += f" AND code IN ({','.join('?' * len(codes))})"
            args = codes
        with closing(db()) as conn:
            return [dict(r) for r in conn.execute(sql + " ORDER BY code", args)]

    @app.get("/daily")
    def daily():
        rows = latest_daily(parse_codes(request.args.get("codes")))
        return jsonify(count=len(rows), rates=rows)

    @app.get("/daily/<code>")
    def daily_one(code):
        rows = latest_daily([code.upper()])
        if not rows:
            return jsonify(error=f"{code.upper()} tidak ditemukan"), 404
        return jsonify(rows[0])

    @app.get("/daily/<code>/history")
    def daily_history(code):
        limit = min(max(request.args.get("limit", 30, type=int), 1), 1000)
        with closing(db()) as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT code, beli, jual, updated_at FROM daily_rates WHERE code=? "
                "ORDER BY updated_at DESC LIMIT ?", (code.upper(), limit))]
        if not rows:
            return jsonify(error=f"{code.upper()} tidak ditemukan"), 404
        return jsonify(code=code.upper(), count=len(rows), history=rows)

    def parse_date():
        raw = request.args.get("date")
        if not raw:
            return today().isoformat(), None
        try:
            return date.fromisoformat(raw).isoformat(), None
        except ValueError:
            return None, (jsonify(error="date harus format YYYY-MM-DD"), 400)

    @app.get("/pajak")
    def pajak():
        d, err = parse_date()
        if err:
            return err
        rows = pajak_rows(d, parse_codes(request.args.get("codes")))
        if not rows:
            return jsonify(error=f"tidak ada kurs pajak untuk {d}"), 404
        head = rows[0]
        return jsonify(kmk=head["kmk"], valid_from=head["valid_from"], valid_to=head["valid_to"],
                       count=len(rows), rates={r["code"]: r["rate"] for r in rows})

    @app.get("/pajak/<code>")
    def pajak_one(code):
        d, err = parse_date()
        if err:
            return err
        rows = pajak_rows(d, [code.upper()])
        if not rows:
            return jsonify(error=f"{code.upper()} tidak ada pada kurs pajak untuk {d}"), 404
        return jsonify(rows[0])

    return app


app = create_app()


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("update")
    u.add_argument("--force", action="store_true", help="abaikan cache file")
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--interval", type=float, default=3, help="jam antar refresh otomatis (0 = mati)")
    args = p.parse_args()

    if args.cmd == "update":
        print(update(args.force))
    else:
        if args.interval > 0:
            threading.Thread(target=refresher, args=(args.interval,), daemon=True).start()
        app.run(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
