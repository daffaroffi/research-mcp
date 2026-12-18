# Testing

Semua test berjalan offline — tanpa jaringan, tanpa API key.

```bash
export IAR_DATA_DIR="$PWD/.iar-data"   # folder tulis-saja untuk DB & cache
pip install -e . pytest
python -m pytest -q tests/test_unit.py tests/test_config_unit.py tests/test_http_unit.py \
  tests/test_security_edges.py tests/test_pdf_unit.py tests/test_db_unit.py
```

## Cakupan

| Area | File |
|---|---|
| Ranking, dedupe, bagian paper, APA 7 | `tests/test_unit.py` |
| Default konfigurasi & email kontak | `tests/test_config_unit.py` |
| Cache key, TTL per host, encoding | `tests/test_http_unit.py` |
| Guard SSRF, nama file aman, path traversal | `tests/test_security_edges.py` |
| Helper host/slug PDF | `tests/test_pdf_unit.py` |
| Dedupe upsert DB (DOI, judul+tahun) | `tests/test_db_unit.py` |

`tests/e2e_smoke.py` memanggil API hidup (GARUDA/OpenAlex) dan tidak termasuk
suite offline.
