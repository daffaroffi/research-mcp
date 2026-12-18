

def cache_prune(max_entries: int) -> int:
    """Keep only the ``max_entries`` newest rows; returns rows removed."""
    if max_entries < 1:
        max_entries = 1
    db = _cache()
    cur = db.execute(
        "DELETE FROM http_cache WHERE k NOT IN ("
        "SELECT k FROM http_cache ORDER BY t DESC LIMIT ?)",
        (max_entries,),
    )
    db.commit()
    return cur.rowcount
