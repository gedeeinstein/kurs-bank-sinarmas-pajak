#!/usr/bin/env python3
"""API kurs sendiri: scrape -> SQLite -> endpoint JSON.

  python3 kurs_api.py update [--force]          # scrape & simpan ke DB (cocok untuk cron)
  python3 kurs_api.py serve --port 8000         # jalankan API (+ refresh otomatis tiap N jam)
  python3 kurs_api.py backfill --weeks 26       # isi riwayat kurs pajak (KMK) ke belakang
  gunicorn -w 2 kurs_api:app                    # alternatif produksi (refresh lewat cron)

Autentikasi (opsional): set env KURS_API_KEY, lalu kirim header  X-API-Key: <key>
(/health, /, /docs, /public/*, favicon, dan logo tetap terbuka).

Database: SQLite (default, lokasi KURS_DB). Untuk PostgreSQL set KURS_DB_ENGINE=postgres
dan PGHOST/PGPORT/PGDATABASE/PGUSER/PGPASSWORD (butuh requirements-postgres.txt).

Endpoint:
  GET /                                 halaman kurs (publik)
  GET /docs                             uji & dokumentasi API (butuh key untuk memanggil data)
  GET /public/rates?date=YYYY-MM-DD     data halaman utama (publik, baca DB saja)
  GET /public/history?code=USD&from=&to=&group=day  riwayat untuk halaman utama (publik)
  GET /health
  GET /daily?codes=USD,EUR&date=...     kurs Sinarmas terbaru (date = kurs terakhir pada/sebelum tanggal itu)
  GET /daily/<code>?date=...            satu mata uang
  GET /daily/<code>/history?from=&to=&date=&limit=30    riwayat
  GET /pajak?date=YYYY-MM-DD&codes=...  kurs pajak (default: yang berlaku hari ini)
  GET /pajak/<code>?date=YYYY-MM-DD
"""
import argparse
import hmac
import os
import sqlite3
import threading
import time
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
from flask import Flask, abort, jsonify, make_response, request, send_from_directory
from werkzeug.exceptions import NotFound

import kurs

DB_ENGINE = os.environ.get("KURS_DB_ENGINE", "").strip().lower() or "sqlite"
if DB_ENGINE not in ("sqlite", "postgres"):
    raise SystemExit(f"KURS_DB_ENGINE harus 'sqlite' atau 'postgres', bukan '{DB_ENGINE}'")
DB_PATH = os.environ.get("KURS_DB", str(Path(__file__).resolve().parent / "kurs.db"))
WIB = timezone(timedelta(hours=7))
BASE_DIR = Path(__file__).resolve().parent
PUBLIC_ENDPOINTS = {"health", "index", "docs", "public_rates", "public_history", "favicon", "logo"}  # tanpa API key

SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_rates (
    code        TEXT NOT NULL,
    updated_at  TEXT NOT NULL,      -- waktu update dari Sinarmas (ISO, WIB)
    beli        DOUBLE PRECISION NOT NULL,
    jual        DOUBLE PRECISION NOT NULL,
    fetched_at  TEXT NOT NULL,
    PRIMARY KEY (code, updated_at)
);
CREATE TABLE IF NOT EXISTS pajak_rates (
    code        TEXT NOT NULL,
    valid_from  TEXT NOT NULL,      -- YYYY-MM-DD
    valid_to    TEXT NOT NULL,
    kmk         TEXT,
    rate        DOUBLE PRECISION NOT NULL,  -- rupiah per 1 unit (JPY sudah dibagi 100)
    fetched_at  TEXT NOT NULL,
    PRIMARY KEY (code, valid_from)
);
CREATE INDEX IF NOT EXISTS idx_pajak_valid ON pajak_rates (valid_from, valid_to);
"""


# tabel -> (kolom primary key, kolom lain)
TABLES = {
    "daily_rates": (("code", "updated_at"), ("beli", "jual", "fetched_at")),
    "pajak_rates": (("code", "valid_from"), ("valid_to", "kmk", "rate", "fetched_at")),
}


def upsert_sql(table):
    """Simpan atau timpa satu baris; sintaks sama untuk SQLite dan PostgreSQL."""
    key, rest = TABLES[table]
    cols = key + rest
    return (f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({','.join('?' * len(cols))}) "
            f"ON CONFLICT ({', '.join(key)}) DO UPDATE SET {', '.join(f'{c}=excluded.{c}' for c in rest)}")


class PgConnection:
    """Koneksi PostgreSQL yang dipakai seperti sqlite3.Connection (placeholder '?')."""

    def __init__(self):
        import psycopg  # hanya dibutuhkan kalau memakai PostgreSQL
        from psycopg.rows import dict_row
        # host, user, password, dll. dibaca libpq dari variabel PG*
        self.raw = psycopg.connect(row_factory=dict_row, connect_timeout=10)

    def execute(self, sql, args=()):
        return self.raw.execute(sql.replace("?", "%s"), args or None)

    def executemany(self, sql, rows):
        with self.raw.cursor() as cur:
            cur.executemany(sql.replace("?", "%s"), rows)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        if exc_type:
            self.raw.rollback()
        else:
            self.raw.commit()

    def close(self):
        self.raw.close()


def db():
    if DB_ENGINE == "postgres":
        return PgConnection()
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with closing(db()) as conn, conn:
        if DB_ENGINE == "postgres":
            # cegah beberapa worker membuat tabel bersamaan; urutan teks disamakan dengan SQLite
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('kurs_schema'))")
            conn.execute(SCHEMA.replace(" TEXT ", ' TEXT COLLATE "C" '))
        else:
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
            upsert_sql("daily_rates"),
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
            upsert_sql("pajak_rates"),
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


def pajak_rows(d, codes, fetch=True):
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
    if not rows and fetch:
        save_pajak(kurs.get_pajak(date=d))
        rows = query()
    return rows


def latest_daily(codes, as_of=None):
    """Kurs Sinarmas terbaru per mata uang; as_of (YYYY-MM-DD) = yang terakhir pada/sebelum tanggal itu."""
    where, args = [], []
    if as_of:
        # updated_at berawalan "YYYY-MM-DDT" dan "T" < "U": mencakup seluruh hari as_of
        where.append("updated_at < ?")
        args.append(as_of + "U")
    if codes:
        where.append(f"code IN ({','.join('?' * len(codes))})")
        args += codes
    # Cari waktu terbaru tiap kode sekali saja, lalu ambil barisnya (subquery per baris sangat lambat).
    newest = ("SELECT code, MAX(updated_at) AS updated_at FROM daily_rates"
              + (f" WHERE {' AND '.join(where)}" if where else "") + " GROUP BY code")
    sql = f"""SELECT r.code, r.beli, r.jual, r.updated_at, r.fetched_at FROM daily_rates r
              JOIN ({newest}) n ON r.code = n.code AND r.updated_at = n.updated_at
              ORDER BY r.code"""
    with closing(db()) as conn:
        return [dict(r) for r in conn.execute(sql, args)]


def daily_history(code, d_from=None, d_to=None, limit=30, per_day=False):
    """Riwayat terbaru dulu. per_day=True: hanya update terakhir tiap tanggal."""
    where, args = "code=?", [code]
    if d_from:
        where += " AND substr(updated_at,1,10) >= ?"
        args.append(d_from)
    if d_to:
        where += " AND substr(updated_at,1,10) <= ?"
        args.append(d_to)
    if per_day:
        where = (f"code=? AND updated_at IN (SELECT MAX(updated_at) FROM daily_rates "
                 f"WHERE {where} GROUP BY substr(updated_at,1,10))")
        args = [code] + args
    sql = f"SELECT code, beli, jual, updated_at FROM daily_rates WHERE {where} ORDER BY updated_at DESC LIMIT ?"
    with closing(db()) as conn:
        return [dict(r) for r in conn.execute(sql, args + [limit])]


def pajak_history(code, d_from=None, d_to=None, limit=30):
    sql = "SELECT code, rate, kmk, valid_from, valid_to FROM pajak_rates WHERE code=?"
    args = [code]
    if d_from:
        sql += " AND valid_to >= ?"
        args.append(d_from)
    if d_to:
        sql += " AND valid_from <= ?"
        args.append(d_to)
    with closing(db()) as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY valid_from DESC LIMIT ?", args + [limit])]


def backfill(weeks, pause=1.0):
    """Isi kurs pajak mundur per pekan. Pekan yang sudah ada di DB dilewati."""
    saved = skipped = 0
    errors = []
    for i in range(weeks):
        d = (today() - timedelta(days=7 * i)).isoformat()
        if pajak_rows(d, [], fetch=False):
            skipped += 1
            continue
        try:
            n = save_pajak(kurs.get_pajak(date=d))
            saved += 1
            print(f"[backfill] {d}: {n} kurs tersimpan", flush=True)
        except (requests.RequestException, RuntimeError, ValueError) as e:
            errors.append({"date": d, "error": str(e)})
            print(f"[backfill] {d}: gagal ({e})", flush=True)
        time.sleep(pause)
    return {"saved_weeks": saved, "skipped_existing": skipped, "errors": errors}


# ---------- Flask ----------

def create_app():
    init_db()
    app = Flask(__name__)
    app.json.sort_keys = False

    api_key = os.environ.get("KURS_API_KEY")  # kosong = tanpa autentikasi

    @app.before_request
    def check_key():
        if api_key and request.endpoint not in PUBLIC_ENDPOINTS:
            sent = request.headers.get("X-API-Key", "")
            if not hmac.compare_digest(sent.encode(), api_key.encode()):
                return jsonify(error="unauthorized"), 401

    @app.errorhandler(requests.RequestException)
    def upstream_down(e):
        return jsonify(error="sumber data tidak bisa diakses", detail=str(e)), 502

    @app.errorhandler(RuntimeError)
    def upstream_bad(e):
        return jsonify(error=str(e)), 502

    def qdate(name, default=None):
        raw = request.args.get(name)
        if not raw:
            return default
        try:
            return date.fromisoformat(raw).isoformat()
        except ValueError:
            abort(make_response(jsonify(error=f"{name} harus format YYYY-MM-DD"), 400))

    def serve_page(name, max_age=0, mimetype=None):
        try:
            resp = send_from_directory(BASE_DIR, name, max_age=max_age, mimetype=mimetype)
        except NotFound:
            return jsonify(error=f"{name} belum ada"), 404
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.get("/")
    def index():
        return serve_page("index.html")

    @app.get("/docs")
    def docs():
        return serve_page("docs.html")

    @app.get("/public/rates")
    def public_rates():
        """Data halaman utama (publik, baca DB saja). ?date=YYYY-MM-DD untuk kurs per tanggal."""
        as_of = qdate("date")
        daily_rows = latest_daily([], as_of)
        if as_of:
            pj = pajak_rows(as_of, [], fetch=False)
        else:
            with closing(db()) as conn:
                pj = [dict(r) for r in conn.execute(
                    "SELECT code, rate, kmk, valid_from, valid_to FROM pajak_rates "
                    "WHERE valid_from = (SELECT MAX(valid_from) FROM pajak_rates) ORDER BY code")]
        head = pj[0] if pj else {}
        with closing(db()) as conn:  # semua kode tersimpan, tidak tergantung ?date=
            codes = {name: [r["code"] for r in conn.execute(f"SELECT DISTINCT code FROM {name}_rates ORDER BY code")]
                     for name in ("daily", "pajak")}
        return jsonify(
            date=as_of,
            codes=codes,
            daily={"updated_at": daily_rows[0]["updated_at"] if daily_rows else None, "rates": daily_rows},
            pajak={"kmk": head.get("kmk"), "valid_from": head.get("valid_from"),
                   "valid_to": head.get("valid_to"), "rates": {r["code"]: r["rate"] for r in pj}})

    @app.get("/public/history")
    def public_history():
        """Riwayat satu mata uang (publik, baca DB saja): ?code=USD&from=&to=&limit=&group=day."""
        code = (request.args.get("code") or "").strip().upper()
        if not (len(code) == 3 and code.isalpha()):
            return jsonify(error="code harus 3 huruf, mis. USD"), 400
        limit = min(max(request.args.get("limit", 30, type=int), 1), 365)
        d_from, d_to = qdate("from"), qdate("to")
        per_day = request.args.get("group") == "day"
        return jsonify(code=code, daily=daily_history(code, d_from, d_to, limit, per_day),
                       pajak=pajak_history(code, d_from, d_to, limit))

    @app.get("/favicon.ico")
    def favicon():
        # isi filenya PNG walaupun berekstensi .ico
        return serve_page("assets/favicon.ico", max_age=86400, mimetype="image/png")

    @app.get("/assets/logo.png")
    @app.get("/assets/logo.svg")
    def logo():
        return serve_page(request.path.lstrip("/"), max_age=86400)

    @app.get("/health")
    def health():
        with closing(db()) as conn:
            d = conn.execute("SELECT MAX(fetched_at) t FROM daily_rates").fetchone()["t"]
            p = conn.execute("SELECT MAX(fetched_at) t FROM pajak_rates").fetchone()["t"]
        return jsonify(status="ok", daily_last_fetch=d, pajak_last_fetch=p)

    @app.get("/daily")
    def daily():
        rows = latest_daily(parse_codes(request.args.get("codes")), qdate("date"))
        return jsonify(count=len(rows), rates=rows)

    @app.get("/daily/<code>")
    def daily_one(code):
        rows = latest_daily([code.upper()], qdate("date"))
        if not rows:
            return jsonify(error=f"{code.upper()} tidak ditemukan"), 404
        return jsonify(rows[0])

    @app.get("/daily/<code>/history")
    def daily_history_route(code):
        limit = min(max(request.args.get("limit", 30, type=int), 1), 1000)
        d = qdate("date")
        rows = daily_history(code.upper(), d or qdate("from"), d or qdate("to"), limit)
        if not rows:
            return jsonify(error=f"{code.upper()} tidak ditemukan pada rentang itu"), 404
        return jsonify(code=code.upper(), count=len(rows), history=rows)

    @app.get("/pajak")
    def pajak():
        d = qdate("date", today().isoformat())
        rows = pajak_rows(d, parse_codes(request.args.get("codes")))
        if not rows:
            return jsonify(error=f"tidak ada kurs pajak untuk {d}"), 404
        head = rows[0]
        return jsonify(kmk=head["kmk"], valid_from=head["valid_from"], valid_to=head["valid_to"],
                       count=len(rows), rates={r["code"]: r["rate"] for r in rows})

    @app.get("/pajak/<code>")
    def pajak_one(code):
        d = qdate("date", today().isoformat())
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
    b = sub.add_parser("backfill")
    b.add_argument("--weeks", type=int, default=26, help="berapa pekan ke belakang (maks 260)")
    b.add_argument("--pause", type=float, default=1.0, help="jeda detik antar permintaan")
    args = p.parse_args()

    if args.cmd == "update":
        print(update(args.force))
    elif args.cmd == "backfill":
        print(backfill(min(max(args.weeks, 1), 260), args.pause))
    else:
        if args.interval > 0:
            threading.Thread(target=refresher, args=(args.interval,), daemon=True).start()
        app.run(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
