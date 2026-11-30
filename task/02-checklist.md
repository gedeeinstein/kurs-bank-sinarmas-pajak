# Task 02: Filter "Riwayat Kurs" tampak hanya menampilkan AUD

Sumber: `task/02-bugs-sebelum-task-01.md`, screenshot `task/02-ref/image.png`.
Dikerjakan **sebelum** Task 01. Status: **selesai di lokal (30 Nov 2026), belum di-commit dan belum di-deploy**.

## Analisa (diperiksa 30 Nov 2026)

### Penyebab utama: data memang tidak ada, tetapi tampilannya menyesatkan

- Bank Sinarmas hanya menyediakan **8 mata uang**: USD, SGD, JPY, HKD, GBP, EUR, CNY, AUD (dicek pada HTML `banksinarmas.com/id/kurs`).
- Kurs pajak KMK berisi **25 mata uang**.
- Dropdown Riwayat menggabungkan keduanya (`fillCodes` di `index.html`), jadi **17 dari 25 pilihan** tidak punya data Sinarmas.
- Urutannya abjad: AUD paling atas (ada data), lalu BND, CAD, CHF (kosong). Ini membuat seolah hanya AUD yang berfungsi.
- Pesan "Tidak ada data pada rentang ini." salah arah, karena masalahnya bukan di rentang tanggal.

### Hasil cek API server (`/public/history`)

| Kode | Riwayat Sinarmas |
|---|---|
| AUD, USD, EUR, GBP, JPY, SGD | ada (5 baris, 27 sampai 30 Nov 2026) |
| CNY, HKD | ada |
| BND, CAD, CHF, MMK | kosong |

Query backend benar. `index.html` di server sama dengan file lokal.
Belum diuji dengan klik di browser. Jika USD/EUR dll. tetap kosong di layar, masalahnya berbeda dan perlu diselidiki ulang.

### Masalah kecil lain di bagian yang sama (dari membaca kode)

1. `fillCodes` hanya membandingkan **jumlah** opsi. Daftar kode yang berbeda dengan jumlah sama tidak diperbarui.
2. Jika pilihan berubah karena filter tanggal di header, riwayat tidak dimuat ulang.
3. `loadHist` tidak menjaga urutan respons. Ganti mata uang dengan cepat bisa menampilkan hasil lama.
4. "Dari" lebih besar dari "Sampai" menghasilkan tabel kosong tanpa penjelasan.

### Catatan data (bukan bug kode)

- Kurs pajak baru menampilkan 1 periode. Kemungkinan `backfill` belum dijalankan di server.
- Riwayat Sinarmas baru ada sejak 27 Nov 2026 dan tidak bisa di-backfill.

## Rencana

Pertahankan semua 25 mata uang (riwayat pajaknya berguna), tetapi beri tahu pengguna mana yang tersedia di Sinarmas.

**Backend (`kurs_api.py`)**: tambahkan di respons `/public/rates`, tidak tergantung `?date=`:

```json
"codes": {"daily": ["AUD", "..."], "pajak": ["AUD", "BND", "..."]}
```

**Frontend (`index.html`)**:

- Dropdown memakai `<optgroup>`: "Tersedia di Bank Sinarmas" dan "Hanya Kurs Pajak". Default tetap USD.
- Kode tanpa data Sinarmas menampilkan: "Bank Sinarmas tidak menyediakan kurs MMK."
- Kode Sinarmas dengan rentang kosong tetap: "Tidak ada data pada rentang ini."
- Jika `codes` belum ada di respons (service belum di-restart), halaman tetap jalan seperti sekarang.

## Checklist

### Backend
- [x] Tambah `codes.daily` dan `codes.pajak` (`SELECT DISTINCT code`) di `/public/rates`

### Frontend
- [x] `fillCodes`: dropdown berkelompok dari `codes`
- [x] `fillCodes`: bandingkan isi daftar, bukan jumlahnya
- [x] `fillCodes`: muat ulang riwayat jika pilihan berubah
- [x] Pesan kosong dibedakan: tidak disediakan bank vs rentang kosong
- [x] `loadHist`: abaikan respons yang sudah usang
- [x] Validasi "Dari" <= "Sampai" dengan pesan yang jelas

### Uji
- [x] 8 mata uang Sinarmas menampilkan riwayat
- [x] MMK, BND, CAD menampilkan pesan "tidak menyediakan", kurs pajak tetap tampil
- [x] Filter Dari saja, Sampai saja, keduanya, dan Dari > Sampai
- [x] Ganti mata uang dengan cepat: hasil sesuai pilihan terakhir
- [x] Pilih tanggal lama di header: dropdown tetap lengkap
- [x] Tampilan mobile dan dark mode

### Deploy
- [ ] `git pull` di server, lalu `sudo systemctl restart kurs-api`
- [ ] Cek `curl -s http://192.168.1.253:8000/public/rates` memuat `codes`
- [ ] (Opsional) `venv/bin/python kurs_api.py backfill --weeks 26` untuk riwayat pajak

## File yang diubah

`kurs_api.py`, `index.html`. Folder `scripts/` berisi salinan lama dan tidak diubah.
