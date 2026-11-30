#!/usr/bin/env python3
"""Pindahkan data dari SQLite (kurs.db) ke PostgreSQL.

  python3 migrate_sqlite_to_postgres.py [kurs.db]

Tujuan diambil dari variabel PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD.
- File SQLite tidak diubah (yang dibaca adalah salinan sementaranya).
- Aman diulang: baris yang sama tidak digandakan, dan baris tujuan yang
  fetched_at-nya lebih baru tidak ditimpa.
- Satu transaksi: kalau ada yang gagal atau verifikasi tidak cocok, tidak ada yang disimpan.
"""
import argparse
import os
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

os.environ["KURS_DB_ENGINE"] = "postgres"  # harus sebelum import kurs_api


def read_sqlite(path, tables):
    """Baca semua baris dari salinan file (termasuk -wal), supaya file asli tidak tersentuh."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "source.db"
        shutil.copyfile(path, copy)
        wal = Path(f"{path}-wal")
        if wal.exists():
            shutil.copyfile(wal, f"{copy}-wal")
        with closing(sqlite3.connect(copy)) as conn:
            check = conn.execute("PRAGMA quick_check").fetchone()[0]
            if check != "ok":
                raise RuntimeError(f"quick_check SQLite gagal: {check}")
            return {t: conn.execute(f"SELECT {', '.join(key + rest)} FROM {t}").fetchall()
                    for t, (key, rest) in tables.items()}


def migrate(api, data):
    """Simpan ke PostgreSQL lalu cocokkan setiap baris sebelum commit."""
    with closing(api.db()) as conn, conn:
        for table, rows in data.items():
            key, rest = api.TABLES[table]
            cols = key + rest
            count = f"SELECT COUNT(*) AS n FROM {table}"
            before = conn.execute(count).fetchone()["n"]
            conn.executemany(
                api.upsert_sql(table) + f" WHERE {table}.fetched_at < excluded.fetched_at", rows)

            stored = {tuple(r[c] for c in key): tuple(r[c] for c in cols)
                      for r in conn.execute(f"SELECT {', '.join(cols)} FROM {table}")}
            newer = 0
            for row in rows:
                got = stored.get(tuple(row[:len(key)]))
                if got == tuple(row):
                    continue
                if got is None or got[-1] < row[-1]:  # kolom terakhir = fetched_at
                    raise RuntimeError(f"verifikasi {table} gagal untuk {row[:len(key)]}: {got} != {row}")
                newer += 1
            after = conn.execute(count).fetchone()["n"]
            print(f"{table}: sumber {len(rows)}, baris baru {after - before}, total tujuan {after}"
                  + (f", {newer} dipertahankan karena tujuan lebih baru" if newer else ""))


def main():
    p = argparse.ArgumentParser(description="Pindahkan data SQLite ke PostgreSQL.")
    p.add_argument("sqlite_db", nargs="?",
                   default=os.environ.get("KURS_DB") or str(Path(__file__).resolve().parent / "kurs.db"))
    path = Path(p.parse_args().sqlite_db)
    if not path.is_file():
        sys.exit(f"File SQLite tidak ditemukan: {path}")

    try:
        import psycopg
    except ImportError:
        sys.exit("psycopg belum terpasang: pip install -r requirements-postgres.txt")
    try:
        import kurs_api as api  # membuat tabel di PostgreSQL bila belum ada
        data = read_sqlite(path, api.TABLES)
        migrate(api, data)
    except (psycopg.Error, sqlite3.Error, OSError, RuntimeError) as e:
        sys.exit(f"GAGAL, tidak ada data yang disimpan: {e}")
    print("Selesai: semua baris cocok.")


if __name__ == "__main__":
    main()
