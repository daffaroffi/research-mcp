# Arsitektur

```
MCP client (stdio)
      │
   server.py            FastMCP, 13 tool, validasi argumen
      │
   iar/
   ├── http.py          client keep-alive per host + cache SQLite + retry Retry-After
   ├── security.py      validate_url (SSRF), stream_download (redirect per-hop, batas byte)
   ├── providers.py     OpenAlex, Crossref, Unpaywall, S2, GARUDA, SINTA (scrape)
   ├── journals.py      pencarian jurnal GARUDA / OpenAlex sources, normalisasi ISSN
   ├── ranking.py       bobot relevansi + dedupe lintas provider
   ├── pdf.py           unduh, SHA-256, ekstraksi per halaman (PyMuPDF), OCR opsional
   ├── analysis.py      pemisah bagian paper + kutipan verbatim per halaman
   ├── litreview.py     tema, gap, referensi APA 7
   ├── db.py            SQLite + FTS5 (papers, journals, pdf_documents, citations, ...)
   └── config.py        semua env
```

## Alur satu pencarian

1. `search_papers` menjalankan provider **paralel** (`asyncio.gather`).
2. Tiap provider memakai client `httpx` yang sudah hidup (TLS tidak di-handshake ulang)
   dan menulis/membaca cache SQLite berdasarkan hash `(versi, method, url, params, body)`.
3. Hasil dinormalisasi ke bentuk sama (`provider, doi, title, year, journal_name, …`).
4. `ranking.dedupe` menyatukan DOI → judul+tahun, menggabungkan `_providers`.
5. `ranking.rank` memberi skor: semantik 0.40, judul 0.20, kebaruan 0.15,
   kelengkapan 0.10, kualitas sumber 0.10, sitasi 0.05.
6. Tiap hasil di-`upsert` ke SQLite, `paper_id` dikembalikan untuk tool berikutnya.

## Kenapa cache di SQLite, bukan memori

Server MCP dijalankan ulang tiap sesi. Cache memori hilang; cache di disk bertahan.
Ukurannya kecil (satu entri 70 KB → hit 0.2 ms) dan bisa dibersihkan dengan menghapus
`$IAR_DATA_DIR/cache/http.db`.

`CACHE_VERSION` di `http.py` sengaja dinaikkan kalau cara decode berubah, supaya entri
lama (yang mungkin rusak) tidak pernah dipakai lagi.

## Kenapa `Accept-Encoding` dihitung runtime

`httpx` hanya bisa men-decode gzip/deflate secara bawaan; `br` dan `zstd` butuh paket
opsional. Kalau header meminta `br` tanpa paket `brotli`, badan respons tidak bisa
dibaca (`UnicodeDecodeError`). `_accept_encoding()` memeriksa paket yang benar-benar
terpasang.

## Retry

`429/5xx` diulang maksimal 2 kali, menghormati `Retry-After`. Kalau `Retry-After`
lebih besar dari `IAR_MAX_RETRY_WAIT` (default 3 s), request langsung dikembalikan gagal:
itu kuota habis, bukan gangguan sementara, dan menunggu 20 detik hanya menggantung client.

## Keamanan unduhan

`validate_url` menolak skema selain http/https, hostname localhost/`metadata.*`, dan
hostname yang resolve ke IP privat/loopback/link-local. `stream_download` mengikuti
redirect secara manual (maks 5), memvalidasi setiap hop, menolak `text/html`, membatasi
ukuran, menulis `.part` lalu rename, dan menolak isi yang tidak diawali `%PDF-`.
