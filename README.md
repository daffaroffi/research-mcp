# research-mcp

MCP server untuk riset akademik Indonesia. Satu server, 13 tool, tiga sumber utama:
**GARUDA**, **SINTA**, dan **OpenAlex** (plus Crossref, Unpaywall, Semantic Scholar).
Bisa mencari paper, memverifikasi jurnal, mengambil PDF legal open-access, mengunduh +
memvalidasi PDF, mengekstrak teks per halaman, menganalisis isi paper, membandingkan
beberapa paper, dan menyusun literature review dengan referensi APA 7.

Dibangun untuk dipakai dari agent/MCP client (Claude Code, Hermes, Cursor, dll) lewat stdio.

## Kenapa repo ini ada

Mencari jurnal Indonesia yang benar-benar terakreditasi SINTA masih menyakitkan: GARUDA
tidak menampilkan peringkat, SINTA tidak punya API publik, dan OpenAlex tidak mengenal
akreditasi Indonesia. Server ini menyatukan ketiganya dan **tidak pernah menebak**:
peringkat SINTA hanya keluar kalau ada bukti dari halaman SINTA itu sendiri, kalau tidak,
hasilnya `unavailable` + `sinta_rank: null`.

## Fitur

- **Pencarian lintas sumber** dengan dedupe DOI → judul+tahun dan ranking berbobot
  (semantik 40%, judul 20%, kebaruan 15%, kelengkapan 10%, kualitas sumber 10%, sitasi 5%).
- **Verifikasi SINTA yang jujur**: `verified / ambiguous / unverified / unavailable`,
  lengkap dengan periode akreditasi per tahun.
- **PDF legal saja**: kandidat diambil dari OpenAlex `best_oa_location` + Unpaywall,
  divalidasi signature `%PDF-`, dibatasi ukuran, disimpan dengan SHA-256 (unduhan ganda
  otomatis terdeteksi sebagai duplikat).
- **Keamanan unduhan**: validasi SSRF (tolak localhost, IP privat, link-local, metadata
  cloud), redirect divalidasi per hop, tolak respons HTML.
- **Ekstraksi per halaman** (PyMuPDF) dengan nomor halaman dipertahankan, lalu analisis
  heuristik bagian paper (abstract, metode, hasil, diskusi, kesimpulan, keterbatasan) yang
  mengutip verbatim dan melaporkan bagian yang tidak terdeteksi sebagai `missing`.
- **Cache respons + koneksi keep-alive** (SQLite) supaya query berulang nyaris gratis.
- **SQLite + FTS5** untuk perpustakaan lokal, jadi pencarian ulang tidak menyentuh jaringan.

## Testing

```bash
export IAR_DATA_DIR="$PWD/.iar-data"     # folder tulis-saja untuk DB & cache
pip install -e . pytest
python -m pytest -q tests/test_unit.py tests/test_config_unit.py tests/test_http_unit.py \
  tests/test_security_edges.py tests/test_pdf_unit.py tests/test_db_unit.py
```

Semua test offline: tidak menyentuh jaringan dan tidak butuh API key.
`tests/e2e_smoke.py` memanggil API hidup (GARUDA/OpenAlex), jadi dijalankan
terpisah. Lihat [docs/TESTING.md](docs/TESTING.md).

## Instalasi

```bash
git clone https://github.com/daffaroffi/research-mcp && cd research-mcp
python3 -m venv .venv && . .venv/bin/activate
pip install -e .            # fastmcp, httpx, beautifulsoup4, lxml, pymupdf
IAR_DATA_DIR=$HOME/research-data python server.py    # stdio transport
```

Daftarkan ke MCP client (contoh Hermes, `~/.hermes/config.yaml`):

```yaml
mcp_servers:
  research-mcp:
    command: /path/to/research-mcp/.venv/bin/python
    args: ["/path/to/research-mcp/server.py"]
    env:
      IAR_DATA_DIR: /path/to/research-data
      IAR_CONTACT_EMAIL: you@example.com
```

## Tools (13)

| Tool | Argumen utama | Fungsi |
|---|---|---|
| `search_papers` | query, year_from, year_to, sources, limit, language, sort_by | cari lintas sumber, dedupe DOI→judul+tahun, ranking |
| `search_indonesian_journals` | query, issn, publisher, sinta_rank, limit | jurnal Indonesia (GARUDA + OpenAlex sources) |
| `search_sinta_journals` | query, sinta_rank, limit, pages | jelajah daftar jurnal SINTA (butuh proxy IP Indonesia) |
| `verify_sinta_journal` | journal_name, issn, eissn | identitas + peringkat SINTA + status verifikasi |
| `verify_paper_metadata` | title, doi, authors, year | cocokkan Crossref vs OpenAlex per field |
| `find_open_access_pdf` | doi, title, authors, year, preferred_sources | kandidat PDF legal + status lisensi |
| `download_paper` | paper_id, pdf_url, storage_mode, name_hint | unduh aman (SSRF/size/signature/SHA-256) |
| `extract_paper_text` | paper_id, extraction_method, pages | teks per halaman (nomor halaman dijaga) |
| `analyze_paper` | paper_id, analysis_type | abstrak, tujuan, metode, hasil, keterbatasan |
| `compare_papers` | paper_ids, comparison_dimensions | bandingkan dimensi antar paper |
| `build_literature_review` | paper_ids, research_topic, citation_style | review tematik + referensi APA 7 |
| `search_local_library` | query, limit | FTS5 pada cache lokal |
| `iar_status` | — | status provider (HTTP code), record, cache, ukuran PDF |

`sort_by`: `relevance`, `recent`, `cited`, `sinta`, `fulltext`.

## Alur khas

```
search_papers(query="literasi digital mahasiswa", sources=["garuda"], limit=6)
  -> paper_id 14
download_paper(paper_id=14)       -> 145.649 byte, sha256 5f2c…
extract_paper_text(paper_id=14)   -> 16 halaman
analyze_paper(paper_id=14)        -> findings + nomor halaman + missing
build_literature_review([14,15], "literasi digital mahasiswa")
```

## Konfigurasi (env)

| Env | Default | Catatan |
|---|---|---|
| `IAR_DATA_DIR` | `/root/research-data` | root database/pdf/extracted/cache/exports |
| `IAR_CONTACT_EMAIL` | `gopix9262@gmail.com` | polite pool Crossref/Unpaywall/OpenAlex |
| `OPENALEX_API_KEY` | kosong | opsional; keyless kena kuota harian |
| `SEMANTIC_SCHOLAR_API_KEY` | kosong | opsional |
| `IAR_SINTA_PROXIES` | kosong | **proxy IP Indonesia** (`host:port`, pisah koma) untuk SINTA |
| `IAR_SINTA_AUTO_PROXY` | mati | `1` = ambil pool proxy publik otomatis (lihat catatan kebijakan) |
| `IAR_HTTP_CACHE` | `1` | `0` = mati, selalu hit jaringan |
| `IAR_HTTP_CACHE_TTL` | `900` | detik, TTL default per host |
| `IAR_HTTP_CACHE_MAX_BYTES` | `4194304` | body lebih besar dari ini tidak di-cache |
| `IAR_MAX_RETRY_WAIT` | `3` | detik; `Retry-After` lebih besar → langsung gagal (kuota habis) |
| `IAR_MAX_PDF_BYTES` | `52428800` | batas ukuran unduhan |
| `IAR_CONCURRENCY` | `4` | batas unduhan paralel |
| `IAR_LLM_BASE_URL` / `IAR_LLM_API_KEY` / `IAR_LLM_MODEL` | kosong | opsional, analisis naratif |

## Performa

Diukur di VPS 4 core (Jerman → Indonesia), median dari beberapa run, sebelum vs sesudah
lapisan `iar/http.py`:

| Operasi | Sebelum | Sesudah | Perubahan |
|---|---|---|---|
| `search_papers` (GARUDA) | 1.404 ms | 174–280 ms | ~6–8× |
| `search_papers` (dua provider paralel) | 1.360 ms | ~890 ms | ~1.5× |
| Request GARUDA (keep-alive) | 1.244 ms | 210 ms | 5.9× |
| Request GARUDA (`Accept-Encoding: identity`) | 681 ms | 210 ms | 3.2× |
| Query berulang (cache SQLite) | 1.400 ms | 0.2 ms | ~7000× |
| `iar_status` (6 probe paralel) | 4.400 ms | 799 ms | 5.5× |
| Pagination GARUDA 3 halaman | 1.595 ms | 276 ms | 5.8× |
| Probe proxy SINTA | 34.2 s | 7.1 s | 4.8× |
| Payload OpenAlex per halaman | 291 KB | 4–71 KB (`select`) | 4–70× lebih kecil |

Penyebab utamanya TLS handshake+transfer tanpa kompresi, bukan parsing: parse HTML
lxml cuma ~39 ms.

## Batasan yang diketahui

- **SINTA memblokir IP non-Indonesia** (HTTP 403 dari `awselb/2.0`). Tanpa
  `IAR_SINTA_PROXIES`, tool SINTA melaporkan `unavailable` dan `sinta_rank: null`, tidak
  menebak. Ini batasan jaringan, bukan bug kode.
- **OpenAlex keyless punya kuota harian.** Saat habis, respons 429 dengan `Retry-After`
  jam-jaman; server langsung melaporkan `HTTP 429: kuota keyless OpenAlex habis` alih-alih
  menggantung. Set `OPENALEX_API_KEY` (gratis) untuk kuota jauh lebih besar.
- PDF dari host jurnal pihak ketiga sering 403/JS-only; server mencoba beberapa kandidat
  berurutan dan melaporkan kegagalan, tidak mengarang isi.
- Analisis memakai heuristik pemisahan bagian (ID/EN). Bagian yang tidak terdeteksi masuk
  `missing` — bukan berarti tidak ada di paper.
- OCR hanya aktif bila `pytesseract` + `tesseract` terpasang.
- Teks tidak diambil lewat GROBID (resource VPS terbatas).

## Kebijakan proxy SINTA

Pool proxy (gratis maupun berbayar) **tidak** dibagikan di repo ini. `IAR_SINTA_AUTO_PROXY`
default mati. Alasannya praktis: pool bersama cepat jebol dan membuat IP operator lain
ikut diblokir. Kalau butuh akses SINTA, sediakan proxy Indonesia sendiri.

## Kredit

Dibangun dan dirawat oleh **Muhammad Daffa Roffi** ([@daffaroffi](https://github.com/daffaroffi)) — 2026.

Berdiri di atas kerja orang lain; tanpa layanan dan proyek berikut, server ini tidak mungkin ada:

- **GARUDA** — Garba Rujukan Digital, Kementerian Pendidikan Tinggi, Sains, dan Teknologi
  RI (<https://garuda.kemdiktisaintek.go.id>). Sumber metadata dan PDF artikel Indonesia.
- **SINTA** — Science and Technology Index, Kemendiktisaintek
  (<https://sinta.kemdiktisaintek.go.id>). Sumber resmi akreditasi jurnal.
- **OpenAlex** — OurResearch (<https://openalex.org>), data terbuka CC0.
- **Crossref** (<https://www.crossref.org>), **Unpaywall** (<https://unpaywall.org>),
  **Semantic Scholar** (<https://www.semanticscholar.org>).
- **FastMCP** (<https://gofastmcp.com>) dan **httpx** (<https://www.python-httpx.org>).
- **BeautifulSoup / lxml**, **PyMuPDF** (Artifex), **SQLite FTS5**.
- **lightnet19/sinta-mcp-server** — inspirasi struktur tool SINTA (MIT); kode SINTA di sini
  ditulis ulang dan diintegrasikan, bukan salinan.

Lisensi kode: MIT. Data dari layanan di atas tetap milik penyedianya masing-masing;
patuhi robots.txt dan batas laju mereka.

## Lisensi

MIT — lihat [LICENSE](LICENSE).
