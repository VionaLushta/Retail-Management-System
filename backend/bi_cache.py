"""Small process-local cache for historical BI results."""
from collections import OrderedDict
from threading import Lock
from time import monotonic

_cache = OrderedDict()
_lock = Lock()
_TTL = 180
_LIMIT = 48


def historical(db, key, calculate):
    info = getattr(db, 'info', None)
    if info is None:
        return calculate()
    key = (info.host, info.port, info.dbname, info.user, *key)
    with _lock:
        item = _cache.get(key)
        if item and item[0] > monotonic():
            _cache.move_to_end(key)
            return item[1]
    result = calculate()
    with _lock:
        _cache[key] = (monotonic()+_TTL, result)
        _cache.move_to_end(key)
        if len(_cache) > _LIMIT:
            _cache.popitem(last=False)
    return result
