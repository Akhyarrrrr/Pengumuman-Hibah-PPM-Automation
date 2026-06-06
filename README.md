# Automasi Pengumuman Hibah PPM USK 2026 

Aplikasi Streamlit untuk membantu LPPM USK membuat surat pengumuman Hibah PPM per pengusul dalam format PDF, mengunduh hasil batch sebagai ZIP, dan mengirimkan PDF tersebut melalui email SMTP.

## Fitur

- Upload data proposal utama dari file Excel.
- Upload data email opsional, lalu merge berdasarkan NIP.
- Preview data dan ringkasan per pengusul.
- Generate PDF per pengusul berdasarkan kombinasi NIP, nama, dan fakultas.
- Generate semua PDF sekaligus dan unduh dalam file ZIP.
- Kirim email satu per satu atau batch dengan lampiran PDF.
- Laporan hasil pengiriman email dalam format CSV.

## Struktur Project

```text
.
|-- app.py             # Aplikasi utama Streamlit
|-- pdf_generator.py   # Helper pemrosesan data dan pembuatan PDF
|-- email_sender.py    # Helper validasi dan pengiriman email SMTP
|-- logo.png           # Logo untuk header PDF
```

## Kebutuhan

- Python 3.12 atau lebih baru
- pip
- Virtual environment Python

Dependensi utama:

- streamlit
- pandas
- openpyxl
- reportlab
- pillow

## Instalasi

Jalankan dari folder project:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install streamlit pandas openpyxl reportlab pillow
```

Jika memakai Command Prompt:

```cmd
python -m venv .venv
.\.venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install streamlit pandas openpyxl reportlab pillow
```

## Menjalankan Aplikasi

```powershell
streamlit run app.py
```

Setelah berjalan, buka URL lokal yang ditampilkan oleh Streamlit, biasanya:

```text
http://localhost:8501
```

## Format Data

### File Proposal Utama

File harus berupa Excel `.xlsx` dan minimal memiliki kolom berikut:

- `Nama`
- `NIP`
- `Fakultas Ketua`
- `No. Proposal`
- `Kode Skema`
- `Judul`
- `Penetapan LPPM`

Kolom dana yang digunakan saat membuat PDF:

- `Dana Disetujui\n(Rp.)`

Di Excel, kolom tersebut biasanya tampil sebagai header dua baris: `Dana Disetujui` dan `(Rp.)`. Untuk proposal dengan status `Tidak Didanai`, nilai dana akan ditampilkan sebagai `-`.

Nilai `Penetapan LPPM` yang umum digunakan:

- `Didanai`
- `Tidak Didanai`

### File Email Opsional

File email juga berupa Excel `.xlsx` dan cukup memiliki kolom:

- `NIP`
- `Email`

Aplikasi akan merge data email ke data proposal utama berdasarkan `NIP`.

## Alur Penggunaan

1. Buka tab `Upload Data`.
2. Upload file proposal utama.
3. Upload file email jika ingin mengirim hasil via email.
4. Cek data pada tab `Preview Data`.
5. Masuk ke tab `Generate PDF`.
6. Generate preview satu pengusul atau generate semua PDF.
7. Unduh PDF satuan atau ZIP semua PDF.
8. Jika ingin mengirim email, masuk ke tab `Kirim Email`.
9. Isi konfigurasi SMTP, kirim email test, lalu kirim semua email.

## Konfigurasi SMTP

Field SMTP diisi langsung dari aplikasi:

- SMTP host, misalnya `smtp.gmail.com`
- SMTP port, biasanya `587`
- STARTTLS aktif
- Email pengirim
- Password atau app password
- Nama pengirim

Jangan commit password, app password, file `.env`, atau data penerima ke Git.

## Catatan Keamanan Data

Project ini memproses data pribadi seperti nama, NIP, fakultas, email, judul proposal, dan status pendanaan. File Excel operasional, laporan pengiriman, PDF hasil generate, ZIP, serta kredensial email sebaiknya tidak dimasukkan ke repository.

File `.gitignore` di project ini sudah disiapkan untuk mengecualikan file tersebut.

