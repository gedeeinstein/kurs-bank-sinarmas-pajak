# Menjalankan di PC Developer

Dua cara: **langsung di Windows** (venv) atau **Docker**. Pilih salah satu.
Database default SQLite; PostgreSQL opsional (bagian D dan E).
Panduan server produksi ada di [README.md](README.md).

Semua perintah memakai **PowerShell** dari folder proyek:

```powershell
git clone https://github.com/gedeeinstein/kurs-bank-sinarmas-pajak.git
cd kurs-bank-sinarmas-pajak
git switch development
```

Aplikasi butuh internet untuk mengambil data dari Bank Sinarmas dan Kemenkeu.

## A. Windows (venv)

### 1. Pasang Python

Python 3.10 atau lebih baru, dari [python.org](https://www.python.org/downloads/windows/)
(centang **Add python.exe to PATH**), atau:

```powershell
winget install Python.Python.3.13
```

Buka terminal baru, lalu cek `python --version`.

### 2. Buat venv dan pasang dependensi

```powershell
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
```

Perintah di panduan ini memanggil `venv\Scripts\python.exe` langsung, jadi venv tidak perlu diaktifkan.

Kalau muncul `Python was not found` (alias Microsoft Store), pakai [uv](https://docs.astral.sh/uv/) sebagai pengganti baris pertama:

```powershell
uv venv venv --seed
```

### 3. Jalankan

```powershell
venv\Scripts\python.exe kurs_api.py serve --port 8000
```

Buka <http://127.0.0.1:8000> (halaman kurs) atau <http://127.0.0.1:8000/docs> (uji API).
Hentikan dengan `Ctrl+C`.

`serve` langsung mengambil data saat mulai (baris `[refresh]` di terminal), lalu tiap 3 jam.
Muat ulang halaman setelah baris itu muncul.

| Yang diubah | Tindakan |
|---|---|
| `index.html`, `docs.html` | refresh browser |
| `kurs.py`, `kurs_api.py` | `Ctrl+C`, lalu jalankan `serve` lagi |
| `requirements.txt` | pasang ulang dependensi (langkah 2, baris pip) |

### 4. Perintah lain

```powershell
venv\Scripts\python.exe kurs_api.py update --force        # ambil data sekarang
venv\Scripts\python.exe kurs_api.py backfill --weeks 26   # riwayat kurs pajak
venv\Scripts\python.exe kurs.py USD EUR --no-cache        # uji scraper saja
venv\Scripts\python.exe kurs_api.py serve --interval 0    # server tanpa refresh otomatis
```

### 5. API key (opsional)

Di Windows file `.env` **tidak dibaca otomatis**. Tanpa key, endpoint data terbuka, cukup untuk lokal.
Untuk menguji autentikasi, set variabel sebelum `serve` (berlaku di terminal itu saja):

```powershell
$env:KURS_API_KEY = "dev-key"
venv\Scripts\python.exe kurs_api.py serve
```

Dari terminal lain:

```powershell
curl.exe -H "X-API-Key: dev-key" http://127.0.0.1:8000/daily/USD
```

## B. Docker

### 1. Pasang Docker Desktop

```powershell
winget install Docker.DockerDesktop
```

Restart PC bila diminta, buka Docker Desktop, tunggu sampai statusnya *running*, lalu cek `docker compose version`.

### 2. Jalankan

```powershell
docker compose up -d --build
docker compose logs -f          # Ctrl+C untuk keluar dari log, container tetap jalan
```

Buka <http://127.0.0.1:8000>. Tidak perlu Python atau cron di PC.

Jika `.env` ada di folder proyek, pengaturannya dipakai (`KURS_API_KEY`, database, port).
Jika port 8000 terpakai:

```powershell
$env:KURS_PORT = "8001"
docker compose up -d
```

### 3. Perintah sehari-hari

```powershell
docker compose restart                 # setelah mengubah kurs.py / kurs_api.py
docker compose up -d --build           # setelah mengubah requirements.txt atau Dockerfile
docker compose exec kurs-api python kurs_api.py update --force
docker compose exec kurs-api python kurs_api.py backfill --weeks 26
docker compose ps
docker compose down                    # berhenti, data tetap ada
docker compose down -v                 # berhenti dan HAPUS database lokal (SQLite dan Postgres)
```

`index.html` dan `docs.html` cukup di-refresh di browser.

## C. Memakai data dari server (opsional)

Database baru hanya berisi data saat ini, jadi grafik baru punya 1 titik. Riwayat Sinarmas tidak bisa di-backfill,
tetapi database server bisa disalin.

Di server:

```bash
cd /home/adi/kurs
sqlite3 kurs.db ".backup 'kurs-backup.db'"
```

Di PC (hentikan aplikasi lokal dulu). Ini **menimpa** database lokal:

```powershell
scp gedeadi@192.168.1.253:/home/adi/kurs/kurs-backup.db .
```

Windows (venv):

```powershell
Remove-Item kurs.db-wal, kurs.db-shm -ErrorAction SilentlyContinue
Move-Item -Force kurs-backup.db kurs.db
```

Docker:

```powershell
docker compose stop
docker compose run --rm --no-deps -u root kurs-api sh -c "rm -f /data/kurs.db-wal /data/kurs.db-shm && cp /app/kurs-backup.db /data/kurs.db && chown app /data/kurs.db"
docker compose up -d
```

## D. PostgreSQL (opsional)

Default aplikasi tetap SQLite. PostgreSQL dipilih lewat `.env`; semua pilihan ada di [.env.example](.env.example).
Butuh Docker Compose 2.20 atau lebih baru.

Buat `.env` dari contoh (lewati kalau sudah ada, lalu salin blok yang diperlukan saja):

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Aktifkan **satu** blok database saja, dan ganti `KURS_API_KEY` serta `PGPASSWORD`.

### D1. Postgres di host yang sama

Pakai blok `[2]`, lalu:

```powershell
docker compose up -d --build
docker compose ps                 # kurs-db harus "healthy"
```

Data tersimpan di volume `kurs-pg`. Password hanya diterapkan saat volume pertama kali dibuat;
mengubah `PGPASSWORD` di `.env` sesudahnya tidak mengubah password di database.

### D2. Postgres di host lain (contoh 192.168.1.252)

**Di host database**, salin `docker-compose.db.yml` ke satu folder, buat `.env` di folder itu:

```ini
PGDATABASE=kurs
PGUSER=kurs
PGPASSWORD=ganti_password_kuat
PGPORT=5433
KURS_PG_BIND=192.168.1.252
```

```bash
docker compose -f docker-compose.db.yml up -d
# hanya host API (contoh 192.168.1.253) yang boleh masuk; port Docker melewati aturan ufw
sudo iptables -I DOCKER-USER -p tcp -m conntrack --ctorigdstport 5433 ! -s 192.168.1.253 -j DROP
```

Aturan `iptables` hilang saat reboot kalau tidak disimpan (mis. paket `iptables-persistent`).
Aturan itu juga memblokir PC lain; untuk uji dari PC developer, izinkan IP-nya.
Koneksi ini tidak dijamin terenkripsi, jadi pakai hanya di jaringan internal.

**Di host API**, pakai blok `[3]`, lalu `docker compose up -d --build`.

## E. Memindahkan data SQLite ke PostgreSQL

Riwayat Bank Sinarmas tidak bisa diambil ulang, jadi pindahkan datanya. Skrip `migrate_sqlite_to_postgres.py`:

- tidak mengubah file SQLite,
- aman diulang: tidak menggandakan baris dan tidak menimpa data tujuan yang lebih baru,
- membatalkan semuanya kalau ada kegagalan atau verifikasi tidak cocok.

Gunakan hasil `.backup` (bagian C) sebagai sumber, bukan file yang sedang ditulis.

**Docker**, `.env` sudah berisi blok `[2]` atau `[3]`, file `kurs-backup.db` ada di folder proyek:

```powershell
docker compose build
docker compose run --rm kurs-api python migrate_sqlite_to_postgres.py /app/kurs-backup.db
docker compose up -d
```

Untuk memindahkan database SQLite yang sebelumnya dipakai container ini:

```powershell
docker compose stop kurs-api
docker compose run --rm kurs-api python migrate_sqlite_to_postgres.py /data/kurs.db
docker compose up -d
```

**Tanpa Docker (server Linux)**, `.env` berisi `KURS_DB_ENGINE=postgres` dan variabel `PG*`
(`PGHOST` diisi alamat database yang bisa dijangkau dari host itu):

```bash
cd /home/adi/kurs
venv/bin/pip install -r requirements-postgres.txt
sqlite3 kurs.db ".backup 'kurs-backup.db'"
set -a && . ./.env && set +a
venv/bin/python migrate_sqlite_to_postgres.py kurs-backup.db
sudo systemctl restart kurs-api
# ulangi sekali lagi untuk data yang masuk di antara backup dan restart
sqlite3 kurs.db ".backup 'kurs-backup.db'"
venv/bin/python migrate_sqlite_to_postgres.py kurs-backup.db
```

Cron `update` pada README sudah memuat `.env`, jadi ikut menulis ke PostgreSQL.

Kembali ke SQLite: set `KURS_DB_ENGINE=sqlite` lalu restart. Data yang masuk selama memakai PostgreSQL
tidak otomatis disalin balik.

Backup PostgreSQL (host database):

```bash
docker compose -f docker-compose.db.yml exec -T kurs-db pg_dump -U kurs -Fc kurs > kurs-$(date +%u).dump
```

### Apakah otomatis? Apakah data aman saat build ulang?

- **Pemindahan data tidak otomatis.** Jalankan skrip secara manual saat pindah ke PostgreSQL. Menjalankannya lagi
  tidak menggandakan data, tetapi baris yang sudah dihapus di PostgreSQL dan masih ada di SQLite akan masuk lagi.
- **Struktur tabel:** saat start, aplikasi hanya membuat tabel yang belum ada (`CREATE TABLE IF NOT EXISTS`).
  Tabel dan data yang sudah ada tidak diubah atau dihapus. Belum ada migrasi struktur otomatis; kalau kelak
  kolom berubah, perlu skrip `ALTER TABLE` tersendiri.
- **Docker:** data ada di volume (`kurs-data` untuk SQLite, `kurs-pg` untuk PostgreSQL), terpisah dari image.

| Perintah / tindakan | Data |
|---|---|
| `docker compose build`, `up -d --build`, `restart`, `stop`, `down` | tetap ada |
| `docker compose down -v`, `docker volume rm` / `prune` | **bisa terhapus** |
| mengganti nama folder proyek (nama volume ikut berubah) | volume baru yang kosong; volume lama masih ada |
| mengganti versi mayor image Postgres (`17` ke `18`) | jangan langsung; `pg_dump` lalu restore |

## F. Pemecahan masalah

| Gejala | Solusi |
|---|---|
| `ModuleNotFoundError: No module named 'flask'` | memakai Python sistem. Pakai `venv\Scripts\python.exe`. |
| `Python was not found` | pasang Python atau pakai `uv venv venv --seed`. |
| Port 8000 terpakai | `serve --port 8001`, atau `KURS_PORT` untuk Docker. |
| Halaman "Belum ada data" | tunggu baris `[refresh]`, atau jalankan `update --force`. |
| `[refresh]` berisi `error` | situs sumber lambat atau tidak terjangkau, coba lagi. |
| `docker: command not found` / daemon tidak jalan | buka Docker Desktop dan tunggu sampai *running*. |
| `password authentication failed` | `PGPASSWORD` berbeda dengan password saat volume Postgres dibuat. |
| `connection refused` / timeout ke Postgres | cek `PGHOST`, `PGPORT`, `KURS_PG_BIND`, dan aturan firewall. |
| `psycopg belum terpasang` / `No module named 'psycopg'` | `pip install -r requirements-postgres.txt`, atau `docker compose build`. |
| `gunicorn` gagal di Windows | gunicorn hanya untuk Linux. Di Windows pakai `serve`. |

> `serve` memakai server pengembangan Flask. Untuk produksi tetap gunakan gunicorn + systemd seperti di README.
