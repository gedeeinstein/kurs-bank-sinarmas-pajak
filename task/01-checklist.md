# Task 01: Tabel kurs Bank Sinarmas + modal grafik

Sumber: `task/01-task-UI.md`.
Referensi: `docs/chart.png`, `docs/tab-table-kurs-bank-sinarmas.png` (folder `docs/` ada di `.gitignore`, jadi hanya ada lokal).
Dikerjakan **setelah** Task 02. Status: **selesai di lokal (30 Nov 2026), belum di-commit dan belum di-deploy**.

## Kebutuhan

1. Di bawah kartu kurs Bank Sinarmas, tambahkan tabel: **Mata Uang, Nilai, Kurs Jual, Kurs Beli, Grafik**.
2. Tombol **Lihat** pada kolom Grafik membuka modal berisi grafik riwayat kurs mata uang tersebut.

## Analisa

- Kartu tetap ada. Tabel ditambahkan di `section#harian` setelah `#cards`.
- Datanya sudah tersedia dari `/public/rates`, jadi tabel tidak butuh endpoint baru.
- Riwayat untuk grafik tersedia di `/public/history`, dibatasi 365 baris. Jika cron berjalan beberapa kali sehari, 365 baris hanya mencakup beberapa bulan, jadi rentang panjang perlu 1 titik per hari.
- **Data masih sedikit**: riwayat Sinarmas mulai 27 Nov 2026 (5 titik per 30 Nov). Grafik tidak akan serapat referensi sampai data terkumpul.
- Halaman berupa satu file tanpa dependensi, dan server ada di LAN.

## Keputusan desain (sudah diterapkan)

| Topik | Keputusan |
|---|---|
| Library grafik | SVG buatan sendiri, tanpa CDN atau library |
| Modal | `<dialog>` bawaan browser (Esc dan fokus sudah ditangani) |
| Garis | satu garis dengan tombol pilih **Jual / Beli**, default Jual |
| Selector di modal | dropdown mata uang Sinarmas, tujuan tetap IDR |
| Tombol tukar (IDR ke valas) | tidak dibuat |
| Teks langganan email di referensi | tidak dibuat |
| Rentang | 7H, 30H, 90H, 1T. Default 30H |
| Titik data | 7H: semua update. Lainnya: update terakhir per hari |
| Filter tanggal di header aktif | grafik berakhir pada tanggal tersebut |
| Kurs pajak | tidak termasuk |

## Rencana

### Backend (`kurs_api.py`)

- `/public/history` menerima `group=day`: hanya update terakhir tiap tanggal, per mata uang.
- Tanpa `group`, perilaku tetap sama.

### Tabel (`index.html`)

- Header biru seperti referensi, memakai warna navy halaman.
- Nilai selalu `1,00` (JPY dari Sinarmas juga per 1 yen).
- Angka memakai format `id-ID` yang sudah ada (`f()`).
- Layar sempit: kolom Nilai disembunyikan, tabel bisa digeser.

### Modal grafik

- Header: `1 GBP = 24.053,40 IDR` (titik terakhir), berubah saat hover atau sentuh, disertai waktu update.
- Garis kurs, titik besar pada data terbaru, gridline, label sumbu Y di kanan, tanggal di sumbu X.
- Sumbu X proporsional terhadap waktu. Sumbu Y menyesuaikan min dan maks data, tidak dari nol.
- Keadaan khusus: memuat, gagal, kosong, hanya 1 titik, semua nilai sama.
- Keterangan di bawah grafik: rentang tanggal data yang tersimpan dan jumlah titik.

## Checklist

### Backend
- [x] Parameter `group=day` pada `daily_history` dan `/public/history`
- [x] Update daftar endpoint di `README.md` dan docstring

### Tabel
- [x] Markup dan CSS tabel di bawah kartu
- [x] Render dari `d.daily.rates`, ikut filter tanggal dan refresh otomatis
- [x] Tombol "Lihat" dengan `aria-label` berisi kode mata uang
- [x] Keadaan kosong saat belum ada data

### Modal
- [x] `<dialog>`: buka, tutup (tombol, Esc, klik backdrop)
- [x] Dropdown mata uang, tombol Jual/Beli, tombol rentang
- [x] Ambil data dari `/public/history`, abaikan respons usang
- [x] Render SVG: garis, titik terakhir, gridline, label sumbu
- [x] Tooltip/crosshair untuk mouse dan sentuh
- [x] Keadaan memuat, gagal, kosong, 1 titik, nilai sama

### Uji
- [x] Ke-8 mata uang bisa dibuka grafiknya
- [x] Nilai di grafik cocok dengan tabel dan `/public/history`
- [x] Ganti rentang, Jual/Beli, dan mata uang
- [x] Mobile (sekitar 360px), tablet, desktop
- [x] Light dan dark mode
- [x] Navigasi keyboard
- [x] Tidak ada error di console browser

### Deploy
- [ ] `git pull` di server, lalu `sudo systemctl restart kurs-api`
- [ ] Cek halaman dan `/public/history?code=USD&group=day`

## Hasil uji lokal (30 Nov 2026)

79/79 pemeriksaan lulus untuk Task 01 dan 02: Python 3.13, Chrome, database sementara berisi salinan data publik server.
Rentang 1 tahun diuji dengan data buatan. Sentuhan diuji dengan emulasi, bukan perangkat asli. Browser lain belum diuji.

## File yang diubah

`index.html`, `kurs_api.py`, `README.md`. Folder `scripts/` tidak diubah.
