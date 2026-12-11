# Performa

Semua angka = median beberapa run di VPS 4 vCPU (lokasi Jerman) mengakses layanan Indonesia
dan global. Metode: `perf_*.py` di sesi pengukuran, lewat MCP stdio nyata atau klien httpx
langsung, bukan estimasi.

## Sebelum vs sesudah

| Operasi | Sebelum | Sesudah | Faktor |
|---|---|---|---|
| `search_papers` (GARUDA saja) | 1.404 ms | 174–280 ms | ~6–8× |
| `search_papers` (GARUDA + OpenAlex) | 1.360 ms (sekuensial) | ~890 ms (paralel) | 1.5× |
| Request GARUDA fresh client | 1.244 ms | 210 ms (keep-alive) | 5.9× |
| Request GARUDA tanpa kompresi | 681 ms | 210 ms | 3.2× |
| Query berulang dari cache SQLite | ~1.400 ms | 0.2 ms | ~7000× |
| `iar_status` (6 probe) | 4.400 ms sekuensial | 799 ms paralel | 5.5× |
| GARUDA 3 halaman | 1.595 ms sekuensial | 276 ms paralel | 5.8× |
| Probe proxy SINTA | 34.2 s sekuensial | 7.1 s paralel | 4.8× |
| Payload OpenAlex per halaman | 291 KB | 4–71 KB (`select`) | hingga 70× lebih kecil |

## Di mana waktu sebenarnya hilang

1. **TLS handshake per request** (bukan parsing). Parse HTML lxml hanya ~39 ms; satu
   request GARUDA baru butuh >1 s untuk membuka koneksi.
2. **Transfer tanpa kompresi.** Dengan `Accept-Encoding: gzip` saja, waktu turun ~30%
   walau koneksi masih baru; dikombinasikan keep-alive jadi 5.9×.
3. **Sekuensial di tempat yang bisa paralel**: halaman GARUDA, provider pencarian,
   probe proxy SINTA, probe status.
4. **Payload kebesaran.** OpenAlex tanpa `select` mengirim 291 KB; dengan field yang
   dipakai hasil tetap sama.

## Batas yang tidak bisa ditembus dari sisi kode

- Latensi jaringan Jerman↔Indonesia: satu round-trip ~200–300 ms. Itu lantai untuk
  request yang benar-benar perlu ke GARUDA.
- SINTA 403 (geo/WAF) — bukan latensi, tapi akses. Butuh proxy IP Indonesia.
- Kuota keyless OpenAlex harian. `Retry-After` bisa ribuan detik; server melaporkan
  gagal cepat alih-alih menunggu.

## Cara mengukur ulang

```bash
IAR_HTTP_CACHE=0 python /path/perf_mcp2.py     # tanpa cache, ukur jaringan
python /path/perf_mcp2.py                      # kedua dan ketiga = cache hit
rm $IAR_DATA_DIR/cache/http.db                 # mulai bersih
```
