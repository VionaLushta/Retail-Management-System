"""Optional HTTPS-origin rehearsal while the API remains loopback-only."""
import os
from urllib.parse import urlsplit


def https_origin():
    origin = os.getenv('RETAIL_HTTPS_ORIGIN')
    if not origin:
        return None
    try:
        parsed=urlsplit(origin)
        valid=(parsed.scheme=='https' and parsed.hostname and parsed.username is None and
               parsed.password is None and not (parsed.path or parsed.query or parsed.fragment) and
               parsed.port in (None,443) and '\\' not in origin and
               all(char.isascii() and not char.isspace() for char in origin) and
               origin==f'https://{parsed.hostname}')
    except ValueError:
        valid=False
    if not valid:
        raise RuntimeError('RETAIL_HTTPS_ORIGIN must be a canonical HTTPS origin.')
    return origin
