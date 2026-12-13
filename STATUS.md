# STATUS — research-mcp v2.0.0

Diperbarui: 2026-12-12 (WIB) · Lokasi: `/root/research-mcp` · Data: `/root/research-data`

## Selesai & terverifikasi (bukan klaim)

| Komponen | Bukti |
|---|---|
| MCP server FastMCP + 13 tool | `tests/e2e_smoke.py` → tool discovery 13/13 |
| E2E suite | `tests/e2e_smoke.py` → **20/20 PASS** |
| Unit suite | `tests/test_unit.py` → **12/12 PASS** (pytest, offline) |
| Lapisan HTTP baru (`iar/http.py`) | keep-alive per host + cache SQLite + retry Retry-After |
| Cache hit | query berulang 1.4 s → 0.2 ms; `iar_status` melaporkan `http_cache` |
| Provider paralel | `search_papers` dua provider 1.360 ms → ~890 ms |
| GARUDA search | 174–280 ms (sebelumnya 1.404 ms) |
| OpenAlex select fields | payload 291 KB → 4–71 KB; `openalex_batch_works` satu request |
| Crossref DOI | 200; confidence 1.0 pada uji PLOS ONE |
| Unpaywall OA | 200; `verified_open_access`, lisensi `cc-by` |
| Semantic Scholar | 200 (tanpa key) |
| PDF download | 599.092 byte, SHA-256 `f8a08ff2b266…`; unduhan kedua → `duplikat` |
| SSRF protection | `127.0.0.1` → `ditolak` |
| Penolakan non-PDF | HTML/404 → `gagal` |
| Ekstraksi per halaman | 11 halaman, 37.852 char |
| Analisis + litreview | sections + pages; APA 7 terbentuk |
| SQLite + FTS5 | `search_local_library` 24–45 ms |

Perbaikan bug saat migrasi ke v2:
1. `openalex_citations` selalu 400 karena `cites:https://doi.org/...` → kini `cites:doi:<doi>` atau `W…`.
2. `Accept-Encoding: gzip, br` tanpa paket `brotli` → `UnicodeDecodeError`; header kini dihitung runtime (`_accept_encoding()`), `brotli` masuk dependency.
3. Retry menghormati `Retry-After` ribuan detik → menggantung 20 s; kini berhenti bila >`IAR_MAX_RETRY_WAIT` dan melaporkan "kuota keyless habis".
4. Entri cache lama (decode rusak) dihindari lewat `CACHE_VERSION`.

## Terblokir (batasan jaringan, bukan bug)

| Integrasi | Alasan | Yang dibutuhkan |
|---|---|---|
| SINTA live | HTTP 403 `awselb/2.0` (geo/WAF) dari VPS Jerman | proxy IP Indonesia (`IAR_SINTA_PROXIES`) |
| OpenAlex keyless | kuota harian habis → HTTP 429 | `OPENALEX_API_KEY` gratis |
| GROBID | tidak dipasang | opsional |
| OCR | `tesseract` tidak ada | `apt install tesseract-ocr` |

## Kebijakan rilis

- Pool proxy **tidak** dibagikan. `IAR_SINTA_AUTO_PROXY` default mati.
- README memuat kredit (penulis + sumber data pihak ketiga).

## Sisa pekerjaan

1. Proxy Indonesia agar SINTA live (butuh dari user/pemakai).
2. Embedding lokal untuk skor semantik nyata.
3. Backfill `journals` + `accreditation_records` saat SINTA terjangkau.


## Cache HTTP & pengujian (2026-12-13)

- `iar.http.cache_clear()`, `cache_prune(max_entries)`, `cache_stats()` untuk mengelola cache respons.
- `iar.http.parse_retry_after()` menghormati `Retry-After` berupa angka maupun HTTP-date.
- `iar.fileio.atomic_write_text()` dipakai saat menulis teks hasil ekstraksi PDF.
- `iar.db.stats()` menghitung baris tiap tabel untuk laporan status.
- Test offline baru: konfigurasi, cache HTTP, guard keamanan, helper PDF, dedupe DB.
