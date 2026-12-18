

def stats() -> dict[str, int]:
    """Return row counts for the main tables (for health/status output)."""
    counts: dict[str, int] = {}
    with db() as conn:
        for table in ("papers", "journals", "authors", "pdf_documents", "extracted_pages"):
            row = conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()
            counts[table] = int(row["c"])
    return counts
