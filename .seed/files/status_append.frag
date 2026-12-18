

## Cache HTTP & pengujian (2026-12-13)

- `iar.http.cache_clear()`, `cache_prune(max_entries)`, `cache_stats()` untuk mengelola cache respons.
- `iar.http.parse_retry_after()` menghormati `Retry-After` berupa angka maupun HTTP-date.
- `iar.fileio.atomic_write_text()` dipakai saat menulis teks hasil ekstraksi PDF.
- `iar.db.stats()` menghitung baris tiap tabel untuk laporan status.
- Test offline baru: konfigurasi, cache HTTP, guard keamanan, helper PDF, dedupe DB.
