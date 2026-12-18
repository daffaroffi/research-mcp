

def cache_clear() -> int:
    """Delete every cached HTTP response; returns the number of rows removed."""
    db = _cache()
    cur = db.execute("DELETE FROM http_cache")
    db.commit()
    return cur.rowcount
