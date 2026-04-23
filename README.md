# Telegram Sales Form Bot + Dashboard

Bot Telegram ini mengirim template form aktivitas sales, menerima balasan form dari chat, lalu menyimpan datanya ke CSV (utama) dan XLSX (opsional). Dashboard web disediakan melalui Streamlit untuk menampilkan insight seperti contoh Anda.

## Kenapa CSV + XLSX
- CSV dipakai sebagai sumber utama karena ringan, cepat append, dan paling stabil untuk data pipeline.
- XLSX dipakai sebagai output laporan karena mudah dibuka tim bisnis.
- Implementasi saat ini: bot selalu menulis ke CSV, lalu mirror ke XLSX jika env XLSX_FILE diisi.

## Fitur Bot
- Command /form untuk mengirim template form.
- Command /contoh untuk contoh pengisian.
- Parse input form dari chat biasa.
- Simpan otomatis ke CSV.
- Sinkronisasi otomatis ke XLSX (opsional).

## Format Kolom Output
Data disimpan dengan kolom berikut:

tanggal,nama_sales,outlet,pic,no_hp,jam_in,jam_out,lokasi,produk_ditawarkan,status,nilai_order,detail_produk,alasan_tidak_order,next_action

## Fitur Dashboard (Web)
- Produktivitas sales: kunjungan, offering rate, order rate, outlet order.
- Conversion funnel berdasarkan sales.
- Sales performance comparison (conversion, avg order, revenue).
- Mapping outlet potential (High, Medium, Low).
- Performa outlet loyal vs sering dikunjungi tapi belum order.
- Produk paling laku/tidak laku.
- Repeat order behavior berdasarkan produk.
- Product distribution gap (sebaran outlet per produk).
- Alasan tidak order (kategori dan persentase).
- Next action tracking + export XLSX dari data terfilter.

## Struktur Form yang Didukung
Gunakan format ini saat kirim data:

[IDENTITAS]
Tanggal:
Nama Sales:
Outlet:
PIC:
No HP:
Jam IN:
Jam Out:
Lokasi:

[AKTIVITAS]
Produk Ditawarkan:
Status: Order/Tidak

[PENJUALAN]
Nilai Order:
Detail Produk:

[ALASAN]
Jika tidak order:

[NEXT ACTION]
Follow up:

## Setup
1. Buat bot Telegram lewat BotFather dan ambil token.
2. Buat virtual environment Python (opsional tapi disarankan).
3. Install dependency:

```bash
pip install -r requirements.txt
```

4. Copy .env.example menjadi .env lalu isi minimal TELEGRAM_BOT_TOKEN.

## Konfigurasi Env
Contoh di file .env:

```env
TELEGRAM_BOT_TOKEN=isi_token_bot_telegram_anda
CSV_FILE=data_sales.csv
XLSX_FILE=data_sales.xlsx
```

Keterangan:
- CSV_FILE: output utama penyimpanan data.
- XLSX_FILE: output Excel mirror (boleh dikosongkan jika tidak perlu).

## Menjalankan Bot

```bash
python bot.py
```

## Menjalankan Dashboard Web

```bash
streamlit run dashboard.py
```

Lalu buka URL lokal yang ditampilkan Streamlit (biasanya http://localhost:8501).

## Validasi Input Penting
- Field dasar wajib: tanggal, nama_sales, outlet, status.
- Jika status = Order, nilai_order dan detail_produk wajib diisi.
- Jika status = Tidak, alasan_tidak_order wajib diisi.

## Rekomendasi Platform Dashboard
- Untuk cepat, fleksibel, dan mudah maintain: dashboard web Streamlit (sudah disiapkan di project ini).
- Untuk kebutuhan enterprise multi-user dengan governance: bisa lanjut ke Metabase atau Power BI setelah data stabil.
