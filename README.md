# Kurs API

API kurs sendiri. Mengambil (scrape) kurs harian **Bank Sinarmas** dan kurs pajak **Kemenkeu (KMK)**, menyimpannya ke **SQLite**, lalu menyajikannya lewat endpoint JSON dan halaman web.

- `/` halaman kurs (publik)
- `/docs` halaman uji API (butuh API key untuk memanggil data)
- `/public/rates` data untuk halaman utama (publik, hanya baca DB)
- `/daily`, `/pajak`, ... endpoint data (butuh `X-API-Key`)

## Struktur

```
kurs/
├── kurs.py            # scraper + cache file + retry
├── kurs_api.py        # SQLite + Flask API (+ perintah update/serve)
├── index.html         # halaman utama
├── docs.html          # halaman uji API
├── assets/            # logo.png (dipakai halaman), logo.svg, favicon.ico
├── requirements.txt
├── .env               # rahasia, TIDAK masuk git
├── .env.example
├── kurs.db            # dibuat otomatis (data + riwayat)
├── cache/             # dibuat otomatis
└── kurs.log           # log cron
```

Menjalankan di PC developer (Windows atau Docker): [DEVELOPMENT.md](DEVELOPMENT.md).

> Server ini juga menjalankan Odoo 8 (Python 2.7). Semua perintah di bawah memakai **venv Python 3** dan tidak menyentuh Python sistem.
> Jangan jalankan `apt install python-is-python3` dan jangan `pip install` di luar venv.

## 1. Instalasi

```bash
cd /home/adi/kurs
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## 2. Konfigurasi (`.env`)

```bash
echo "KURS_API_KEY=$(openssl rand -hex 24)" > .env
chmod 600 .env
```

| Variabel | Fungsi | Default |
|---|---|---|
| `KURS_API_KEY` | Kunci untuk header `X-API-Key`. Kosong = API terbuka. | kosong |
| `KURS_DB_ENGINE` | `sqlite` atau `postgres` ([DEVELOPMENT.md](DEVELOPMENT.md) bagian D) | `sqlite` |
| `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD` | Koneksi PostgreSQL (hanya bila `postgres`) | bawaan libpq |
| `KURS_DB` | Lokasi file SQLite | `./kurs.db` |
| `KURS_CACHE_DIR` | Lokasi cache scraping | `./cache` |

Format `KEY=value`, tanpa `export` dan tanpa spasi di sekitar `=`.

## 3. Uji manual

```bash
source venv/bin/activate
python3 kurs_api.py update            # scrape lalu simpan ke kurs.db
python3 kurs_api.py serve --port 8000 # server dev (Ctrl+C untuk berhenti)
```

## 4. Service systemd

Buat `/etc/systemd/system/kurs-api.service`:

```ini
[Unit]
Description=Kurs API (Sinarmas + Kemenkeu)
After=network.target

[Service]
User=gedeadi
WorkingDirectory=/home/adi/kurs
EnvironmentFile=/home/adi/kurs/.env
ExecStart=/home/adi/kurs/venv/bin/gunicorn -w 2 -b 192.168.1.253:8000 kurs_api:app
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Pilihan alamat bind pada `-b`:

| Nilai | Artinya |
|---|---|
| `127.0.0.1:8000` | hanya bisa diakses dari server itu sendiri |
| `192.168.1.253:8000` | hanya lewat IP LAN tersebut |
| `0.0.0.0:8000` | semua interface (LAN, Tailscale, dll.) |

Aktifkan:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now kurs-api
systemctl status kurs-api              # harus "active (running)"
```

Perintah sehari-hari:

```bash
sudo systemctl restart kurs-api        # restart
sudo systemctl stop kurs-api           # berhenti
sudo systemctl status kurs-api
sudo journalctl -u kurs-api -f         # log langsung
sudo journalctl -u kurs-api -n 100     # 100 baris terakhir
```

(Tanpa `sudo`, `journalctl` kosong kecuali user ada di grup `systemd-journal`.)

## 5. Jadwal update data (cron)

Gunicorn tidak menjalankan refresh otomatis, jadi data diperbarui lewat cron milik user `gedeadi`:

```bash
crontab -e
```

```cron
# setiap hari 07:58 (zona waktu server, cek: timedatectl)
58 7 * * * cd /home/adi/kurs && set -a && . ./.env && set +a && venv/bin/python kurs_api.py update --force >> kurs.log 2>&1
```

Variasi: `58 * * * *` untuk tiap jam, atau `58 8,12,16,20 * * *` untuk 4x sehari.
Kurs pajak hanya berubah seminggu sekali; Sinarmas biasanya diperbarui sekali sehari.

Cek hasil: `tail kurs.log` dan `curl http://192.168.1.253:8000/health`.

### Mengisi riwayat kurs pajak (backfill)

Kemenkeu menyediakan kurs per tanggal, jadi riwayat KMK bisa diisi mundur sekali jalan:

```bash
cd /home/adi/kurs && source venv/bin/activate
python3 kurs_api.py backfill --weeks 26     # 26 pekan (~6 bulan); maks 260
```

Pekan yang sudah ada di DB dilewati, jadi aman diulang. Ada jeda 1 detik per permintaan (`--pause`).
Riwayat **Bank Sinarmas tidak bisa di-backfill**: situsnya hanya menampilkan kurs saat ini, jadi riwayatnya
terkumpul sejak cron `update` pertama berjalan.

## 6. Cara update aplikasi

### Apa yang perlu di-restart?

| Yang berubah | Tindakan |
|---|---|
| `index.html` / `docs.html` | **tidak perlu restart** (dibaca dari disk tiap request, cukup refresh browser) |
| `assets/` (logo, favicon) | tidak perlu restart; browser menyimpannya 1 hari, pakai Ctrl+F5 |
| `kurs.py` / `kurs_api.py` | `sudo systemctl restart kurs-api` |
| `.env` | `sudo systemctl restart kurs-api` |
| `requirements.txt` (dependensi baru) | `pip install -r requirements.txt` lalu restart |
| file service systemd | `sudo systemctl daemon-reload` lalu restart |
| jadwal cron | tidak perlu apa-apa; `update` memakai kode terbaru di setiap run |

### Prosedur (dengan git)

```bash
cd /home/adi/kurs
git pull
source venv/bin/activate
pip install -r requirements.txt        # aman diulang; hanya memasang yang kurang
sudo systemctl restart kurs-api
systemctl status kurs-api --no-pager
curl -s http://192.168.1.253:8000/health
```

### Prosedur (tanpa git, ganti file manual)

```bash
cd /home/adi/kurs
cp kurs_api.py kurs_api.py.bak         # cadangan
nano kurs_api.py                       # tempel versi baru
python3 -m py_compile kurs_api.py && echo OK   # cek sintaks sebelum restart
sudo systemctl restart kurs-api
```

### Rollback jika bermasalah

```bash
git log --oneline                      # cari commit sebelumnya
git checkout <commit> -- kurs_api.py   # atau: cp kurs_api.py.bak kurs_api.py
sudo systemctl restart kurs-api
```

### Database

Skema dibuat otomatis (`CREATE TABLE IF NOT EXISTS`), jadi update kode biasa tidak menghapus data. Cadangan:

```bash
sqlite3 kurs.db ".backup 'kurs-backup.db'"
```

Kalau `sqlite3` belum ada: `sudo apt install sqlite3`. Menyalin `kurs.db` langsung dengan `cp` kurang aman karena mode WAL.

## 7. Endpoint

Semua kecuali `/`, `/docs`, `/public/*`, `/health`, `/favicon.ico`, `/assets/logo.png`, `/assets/logo.svg` butuh header `X-API-Key`. Endpoint `/public/rates?date=` dan `/public/history?code=&from=&to=&limit=&group=day` dipakai halaman utama (hanya baca DB). `group=day` mengembalikan update Sinarmas terakhir per tanggal (dipakai grafik); `limit` maks. 365. `/public/rates` juga memuat `codes`, yaitu daftar mata uang yang tersimpan per sumber.

| Endpoint | Isi |
|---|---|
| `/health` | status dan waktu fetch terakhir |
| `/daily?codes=USD,EUR&date=YYYY-MM-DD` | kurs Sinarmas terbaru; dengan `date` = kurs terakhir pada/sebelum tanggal itu |
| `/daily/<code>?date=...` | satu mata uang |
| `/daily/<code>/history?from=&to=&date=&limit=30` | riwayat (filter tanggal opsional) |
| `/pajak?date=YYYY-MM-DD&codes=...` | kurs pajak yang berlaku pada tanggal itu (default hari ini) |
| `/pajak/<code>?date=...` | satu mata uang |

Contoh:

```bash
curl -H "X-API-Key: $KURS_API_KEY" http://192.168.1.253:8000/pajak/USD
```

Dari Odoo 8 (Python 2):

```python
import json, urllib2
req = urllib2.Request("http://192.168.1.253:8000/pajak/USD",
                      headers={"X-API-Key": KURS_API_KEY})
rate = json.load(urllib2.urlopen(req, timeout=10))["rate"]
```

Catatan: JPY dinyatakan **per 1 yen** (nilai KMK dibagi 100). `/pajak` untuk tanggal yang belum ada di DB akan mengambil dari Kemenkeu lalu menyimpannya.

## 8. Pemecahan masalah

| Gejala | Penyebab / solusi |
|---|---|
| `curl: (7) Failed to connect` | service belum jalan, atau alamat bind tidak sesuai. Cek `systemctl status kurs-api` dan `ss -ltnp \| grep 8000`. |
| `curl` gagal tepat setelah restart | gunicorn belum selesai bind; tunggu 1-2 detik. |
| `Address already in use` | ada proses lain di port 8000 (mis. gunicorn manual yang lupa dihentikan). Cek `ss -ltnp \| grep 8000`. |
| `{"error":"unauthorized"}` | header `X-API-Key` kosong/salah, atau `.env` berubah tanpa restart. |
| Halaman utama "Gagal memuat data" | `kurs_api.py` belum versi terbaru (tidak punya `/public/rates`), atau service mati. |
| Halaman utama "Belum ada data" | DB kosong. Jalankan `python3 kurs_api.py update --force`. |
| `daily` berisi `ConnectTimeoutError` | situs sumber lambat/tidak terjangkau; ada retry dan cache lama dipakai (`"stale": true`). Biasanya sementara. |
| `Tabel ... tidak ditemukan` | struktur HTML situs sumber berubah; selector di `kurs.py` perlu disesuaikan. |
| `SyntaxError` pada f-string | memakai `python` (2.7) bukan `python3`/venv. |
| `journalctl` kosong | pakai `sudo journalctl -u kurs-api`. |

## 9. Keamanan

- Jangan commit `.env`. Ganti `KURS_API_KEY` bila pernah terlihat di chat, log, atau layar bersama.
- API belum memakai HTTPS. Di LAN/Tailscale biasanya cukup; untuk akses lebih luas taruh di belakang reverse proxy dengan TLS dan batasi dengan firewall (`ufw allow from <IP> to any port 8000 proto tcp`).
- `/public/rates` terbuka tanpa key. Datanya publik dari sumbernya dan endpoint ini tidak memicu scraping.
