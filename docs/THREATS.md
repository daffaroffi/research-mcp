# Model ancaman & mitigasi

Server ini menerima URL dari model/agent dan mengambil byte dari internet. Titik risiko
utamanya adalah SSRF (server-side request forgery) dan eksekusi konten tak terpercaya.

## 1. SSRF lewat `download_paper` / `find_open_access_pdf`

**Ancaman.** Agent disuruh mengunduh `http://169.254.169.254/latest/meta-data/...` atau
`http://127.0.0.1:7801/...` untuk membaca kredensial atau memanggil layanan internal
(HITL bridge di port 7801, gateway browser 8899).

**Mitigasi** (`iar/security.py:validate_url`):
- hanya `http`/`https`;
- tolak hostname `localhost`, `metadata.*`, `*.internal`;
- resolve DNS, tolak IP privat/loopback/link-local/reserved (`ipaddress.is_private`,
  `is_loopback`, `is_link_local`, `is_reserved`).

**Sisa risiko.** DNS rebinding (nama resolve ke IP publik saat validasi, lalu ke IP privat
saat koneksi). Diterima karena redirect divalidasi ulang per hop dan file yang diunduh
harus lolos signature PDF; membaca respons non-PDF ditolak. Untuk kebutuhan lebih ketat,
pasang egress firewall.

## 2. Redirect berantai

Redirect diikuti manual maksimal 5 hop, setiap tujuan divalidasi ulang. Ini menutup trik
`https://situs-publik/redirect?to=http://127.0.0.1`.

## 3. Konten berbahaya menyamar sebagai PDF

- Tolak `Content-Type: text/html`.
- Wajib diawali `%PDF-`; kalau tidak, file `.part` dihapus dan status `gagal`.
- Batas ukuran `IAR_MAX_PDF_BYTES` (default 50 MiB) dicek saat streaming, bukan setelah.

## 4. Path traversal saat menyimpan file

`safe_filename()` membuang pemisah path dan karakter aneh; `resolve_under()` memastikan
path akhir tetap di bawah direktori data.

## 5. Injeksi prompt lewat HTML/abstrak

Konten dari GARUDA/OpenAlex dikembalikan sebagai teks ke model. Teks pihak ketiga harus
diperlakukan sebagai data, bukan instruksi. Server tidak mengeksekusi apa pun dari konten;
tanggung jawab menolak instruksi ada di sisi agent (aturan rank-0).

## 6. SQL

Semua query memakai parameter binding. Satu-satunya string yang diinterpolasi adalah nama
tabel dari daftar konstanta internal.

## 7. Kredensial

`OPENALEX_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`, `IAR_LLM_API_KEY` dibaca dari env dan
tidak pernah ditulis ke respons tool atau log. `iar_status` hanya melaporkan boolean
`llm_analysis`.

## 8. Proxy SINTA

Proxy diperlakukan sebagai jalur jaringan, bukan penyimpanan data. Kredensial proxy (bila
ada) tidak ditulis ke cache. Setiap respons yang berhasil di-cache per URL, bukan per proxy.
