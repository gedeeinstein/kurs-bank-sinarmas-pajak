#!/usr/bin/env python3
"""Scraper kurs: Bank Sinarmas (harian) dan Kemenkeu (kurs pajak).

Fitur: retry otomatis, cache file (fallback ke cache lama kalau situs down).
Pakai:  python3 kurs.py USD EUR [--date 2026-11-18] [--no-cache]
"""
import argparse
import json
import os
import re
import tempfile
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

DAILY_URL = "https://www.banksinarmas.com/id/kurs"
PAJAK_URL = "https://fiskal.kemenkeu.go.id/informasi-publik/kurs-pajak"

CACHE_DIR = Path(os.environ.get("KURS_CACHE_DIR", Path(__file__).resolve().parent / "cache"))
TTL_DAILY = 60 * 60        # Sinarmas: 1 jam
TTL_PAJAK = 6 * 60 * 60    # Kemenkeu: 6 jam (berubah seminggu sekali)
TIMEOUT = (10, 30)         # (connect, read) detik

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mozilla/5.0"})
SESSION.mount("https://", HTTPAdapter(max_retries=Retry(
    total=3, backoff_factor=1, status_forcelist=(500, 502, 503, 504)
)))

_MONTHS = ["jan", "feb", "mar", "apr", "mei", "jun", "jul", "agu", "sep", "okt", "nov", "des"]
_ALIASES = {"may": "mei", "aug": "agu", "oct": "okt", "dec": "des"}


# ---------- helpers ----------

def month_num(name):
    """'Nov'/'November'/'Desember'/'Mei' -> 1..12 (ValueError kalau tidak dikenal)."""
    key = name.lower()[:3]
    return _MONTHS.index(_ALIASES.get(key, key)) + 1


def parse_updated(text):
    """'27 Nov 2026 15:17WIB' -> '2026-11-27T15:17+07:00'."""
    m = re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})\s+(\d{1,2}):(\d{2})", text or "")
    if not m:
        return None
    try:
        mon = month_num(m.group(2))
    except ValueError:
        return None
    d, y, hh, mm = int(m.group(1)), int(m.group(3)), int(m.group(4)), m.group(5)
    return f"{y:04d}-{mon:02d}-{d:02d}T{hh:02d}:{mm}+07:00"


def parse_validity(text):
    """'KMK Nomor 56/MK/EF.2/2026 Tanggal berlaku: 25 November 2026 - 01 Desember 2026'
    -> (kmk, valid_from, valid_to) dengan tanggal ISO."""
    m = re.search(
        r"KMK Nomor\s+(\S+).*?berlaku:\s*(\d{1,2})\s+(\w+)\s+(\d{4})\s*-\s*(\d{1,2})\s+(\w+)\s+(\d{4})",
        text or "",
    )
    if not m:
        return None, None, None
    try:
        a = f"{int(m.group(4)):04d}-{month_num(m.group(3)):02d}-{int(m.group(2)):02d}"
        b = f"{int(m.group(7)):04d}-{month_num(m.group(6)):02d}-{int(m.group(5)):02d}"
    except ValueError:
        return m.group(1), None, None
    return m.group(1), a, b


def parse_sinarmas(text):
    """'Rp.18280.00' -> 18280.0 (titik = desimal)."""
    return float(text.replace("Rp.", "").strip())


def parse_kemenkeu(text):
    """'18.263,00' -> 18263.0 (titik = ribuan, koma = desimal)."""
    return float(text.strip().replace(".", "").replace(",", "."))


def fetch_soup(url, params=None):
    r = SESSION.get(url, params=params, timeout=TIMEOUT)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")


def cached(key, ttl, fn):
    """Cache JSON di file. Kalau fetch gagal dan ada cache lama, pakai cache lama (stale=True)."""
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        return fn()
    path = CACHE_DIR / f"{key}.json"
    old = None
    if path.exists():
        try:
            candidate = json.loads(path.read_text())
            if (isinstance(candidate, dict) and "ts" in candidate
                    and isinstance(candidate["data"], dict)):
                old = candidate
        except (OSError, UnicodeDecodeError, ValueError):
            old = None
        if old and isinstance(old["ts"], (int, float)) and time.time() - old["ts"] < ttl:
            return old["data"]
    try:
        data = fn()
    except (requests.RequestException, RuntimeError):
        if old:
            return {**old["data"], "stale": True}
        raise
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=CACHE_DIR)
        os.close(fd)
        tmp = Path(tmp_name)
        tmp.write_text(json.dumps({"ts": time.time(), "data": data}), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass
    return data


def _pick(rates, codes):
    return {c: v for c, v in rates.items() if not codes or c in codes}


# ---------- scrapers ----------

def _scrape_daily():
    soup = fetch_soup(DAILY_URL)
    table = soup.select_one("table.tbl2_syad")
    if not table:
        raise RuntimeError("Tabel Sinarmas tidak ditemukan (struktur HTML berubah?)")

    rates = {}
    for row in table.select("tr"):
        td = row.find_all("td")
        if len(td) < 4:
            continue
        rates[td[1].get_text(strip=True).upper()] = {
            "beli": parse_sinarmas(td[2].get_text()),
            "jual": parse_sinarmas(td[3].get_text()),
        }

    m = re.search(r"update tanggal\s+(.+?WIB)", soup.get_text())
    updated = m.group(1) if m else None
    return {"updated": updated, "updated_at": parse_updated(updated), "rates": rates}


def _scrape_pajak(date=None):
    soup = fetch_soup(PAJAK_URL, params={"date": date} if date else None)
    table = soup.select_one("table.kurs-pajak-table")
    if not table:
        raise RuntimeError("Tabel kurs pajak tidak ditemukan")

    rates = {}
    for row in table.select("tbody tr"):
        td = row.find_all("td")
        if len(td) < 4:
            continue
        m = re.search(r"\(([A-Z]{3})\)", td[1].get_text())
        if not m:
            continue
        value = parse_kemenkeu(td[2].get_text(strip=True))
        if m.group(1) == "JPY":  # KMK menampilkan per 100 yen -> samakan per 1 yen
            value /= 100
        rates[m.group(1)] = value

    meta = soup.select_one(".informasi-document-meta")
    info = meta.get_text(" ", strip=True) if meta else None
    kmk, valid_from, valid_to = parse_validity(info)
    return {"info": info, "kmk": kmk, "valid_from": valid_from, "valid_to": valid_to, "rates": rates}


# ---------- public API ----------

def get_daily(codes=None, use_cache=True):
    data = cached("daily", TTL_DAILY, _scrape_daily) if use_cache else _scrape_daily()
    return {**data, "rates": _pick(data["rates"], codes)}


def get_pajak(codes=None, date=None, use_cache=True):
    if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise ValueError("date harus format YYYY-MM-DD")
    if use_cache:
        data = cached(f"pajak_{date or 'current'}", TTL_PAJAK, lambda: _scrape_pajak(date))
    else:
        data = _scrape_pajak(date)
    return {**data, "rates": _pick(data["rates"], codes)}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("codes", nargs="*", default=["USD", "EUR"], help="kode mata uang, mis. USD EUR JPY")
    p.add_argument("--date", help="tanggal kurs pajak, YYYY-MM-DD")
    p.add_argument("--no-cache", action="store_true", help="abaikan cache, ambil langsung dari situs")
    args = p.parse_args()
    codes = {c.upper() for c in args.codes}
    use_cache = not args.no_cache

    result = {}
    for name, fn in (("daily", lambda: get_daily(codes, use_cache)),
                     ("pajak", lambda: get_pajak(codes, args.date, use_cache))):
        try:
            result[name] = fn()
        except (requests.RequestException, RuntimeError, ValueError) as e:
            result[name] = {"error": str(e)}

    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
