"""Smoke test end-to-end: MCP stdio handshake + tool nyata + PDF download/extract."""
from __future__ import annotations

import asyncio
import json
import os
import sys

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = StdioTransport(command=os.environ.get("PYTHON", sys.executable),
                        args=[os.path.join(ROOT, "server.py")], cwd=ROOT,
                        env={"IAR_DATA_DIR": os.environ.get("IAR_DATA_DIR", "/root/research-data"),
                             "IAR_CONTACT_EMAIL": os.environ.get("IAR_CONTACT_EMAIL", "gopix9262@gmail.com")})
REPORT: list[dict] = []


def ok(name, cond, detail=""):
    REPORT.append({"test": name, "pass": bool(cond), "detail": str(detail)[:400]})


async def main() -> int:
    async with Client(SERVER) as c:
        tools = await c.list_tools()
        names = sorted(t.name for t in tools)
        expected = {
            "search_papers", "search_indonesian_journals", "verify_sinta_journal",
            "verify_paper_metadata", "find_open_access_pdf", "download_paper",
            "extract_paper_text", "analyze_paper", "compare_papers",
            "build_literature_review", "search_local_library", "iar_status",
        }
        ok("tool_discovery", expected <= set(names), f"{len(names)} tools: {names}")

        st = (await c.call_tool("iar_status", {})).data
        ok("iar_status", "provider_http" in st, json.dumps(st.get("provider_http")))
        print("STATUS", json.dumps(st.get("provider_http")), file=sys.stderr)

        sp = (await c.call_tool("search_papers", {"query": "machine learning kesehatan",
                                                 "sources": ["garuda", "openalex"], "limit": 5})).data
        ok("search_papers_garuda_openalex", sp.get("count", 0) >= 3,
           f"count={sp.get('count')} errors={sp.get('source_errors')}")

        oa = (await c.call_tool("search_papers", {"query": "microplastic Indonesia",
                                                 "sources": ["garuda", "openalex"], "limit": 5})).data
        ok("search_dedupe", all("paper_id" in r for r in oa.get("results", [])),
           f"count={oa.get('count')}")

        sj = (await c.call_tool("search_indonesian_journals", {"query": "kesehatan masyarakat", "limit": 5})).data
        ok("search_journals", sj.get("count", 0) >= 1, f"count={sj.get('count')} err={sj.get('errors')}")

        si = (await c.call_tool("verify_sinta_journal", {"issn": "2085-4145"})).data
        ok("sinta_honest_status", si.get("verification_status") in
           ("verified", "unverified", "unavailable", "ambiguous", "expired"),
           f"{si.get('verification_status')} rank={si.get('sinta_rank')} note={si.get('note')}")
        ok("sinta_no_fabrication", si.get("sinta_rank") is None if si.get("verification_status") == "unavailable" else True,
           "rank harus None saat unavailable")

        # DOI nyata + OA PDF (PLOS ONE, CC-BY)
        doi = "10.1371/journal.pone.0281234"
        cr = (await c.call_tool("verify_paper_metadata", {"doi": doi})).data
        ok("crossref_doi", bool(cr.get("crossref")), f"title={str((cr.get('crossref') or {}).get('title'))[:60]}")
        ok("metadata_confidence", cr.get("confidence") is not None, f"conf={cr.get('confidence')} status={cr.get('status')}")

        fo = (await c.call_tool("find_open_access_pdf", {"doi": doi, "preferred_sources": ["unpaywall", "openalex"]})).data
        ok("find_oa_pdf", bool(fo.get("candidates")), f"n={fo.get('count')} status={fo.get('access_status')}")
        c0 = (fo.get("candidates") or [{}])[0]
        ok("oa_license_honesty", c0.get("access_status") in ("verified_open_access", "open_url_license_unknown"),
           f"license={c0.get('license')} status={c0.get('access_status')}")

        dl = (await c.call_tool("download_paper", {"pdf_url": c0.get("pdf_url", ""), "name_hint": "plos_0281234"})).data
        ok("download_pdf", dl.get("status") in ("ok", "duplikat") and
           (dl.get("bytes", 0) > 20000 or dl.get("status") == "duplikat"),
           f"status={dl.get('status')} bytes={dl.get('bytes')} sha={str(dl.get('sha256'))[:12]}")
        pid = dl.get("paper_id")
        dup = (await c.call_tool("download_paper", {"pdf_url": c0.get("pdf_url", ""), "name_hint": "plos_0281234"})).data
        ok("duplicate_detection", dup.get("status") == "duplikat", dup.get("status"))

        bad = (await c.call_tool("download_paper", {"pdf_url": "http://127.0.0.1:8899/secret.pdf"})).data
        ok("ssrf_blocked", bad.get("status") in ("ditolak", "gagal"),
           f"{bad.get('status')} {str(bad.get('reason'))[:80]}")
        html = (await c.call_tool("download_paper", {"pdf_url": "https://example.com/index.html"})).data
        ok("html_rejected", html.get("status") == "gagal", f"{html.get('status')} {str(html.get('reason'))[:80]}")

        ex = (await c.call_tool("extract_paper_text", {"paper_id": pid})).data
        ok("extract_pages", ex.get("status") == "ok" and ex.get("pages", 0) > 0,
           f"pages={ex.get('pages')} chars={ex.get('total_chars')}")

        an = (await c.call_tool("analyze_paper", {"paper_id": pid})).data
        has_pages = any(v and v.get("pages") for v in (an.get("findings") or {}).values() if isinstance(v, dict))
        ok("analyze_with_pages", an.get("status") == "ok" and has_pages,
           f"sections={an.get('sections_found')} missing={(an.get('missing') or [])[:5]}")

        lr = (await c.call_tool("build_literature_review", {"paper_ids": [pid],
                                                           "research_topic": "microplastic Indonesia"})).data
        ok("litreview", lr.get("status") in ("ok", "sebagian") and lr.get("references"),
           f"refs={len(lr.get('references') or [])} len_ref={len((lr.get('references') or [''])[0])}")

        cp = (await c.call_tool("compare_papers", {"paper_ids": [pid]})).data
        ok("compare", cp.get("status") == "ok", f"papers={len(cp.get('papers') or [])}")

        lc = (await c.call_tool("search_local_library", {"query": "microplastic"})).data
        ok("local_fts", lc.get("count", 0) >= 1, f"count={lc.get('count')}")

    for r in REPORT:
        print(("PASS " if r["pass"] else "FAIL ") + r["test"] + " :: " + r["detail"])
    fails = [r for r in REPORT if not r["pass"]]
    print(f"\n{len(REPORT)-len(fails)}/{len(REPORT)} passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
