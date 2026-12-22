"""Allowlisted request telemetry. Never records payloads, headers or raw paths."""
from datetime import datetime, timezone
import json
import logging
from time import perf_counter
from uuid import uuid4

logger = logging.getLogger('retail.http')


async def observe(request, dispatch):
    request_id = uuid4().hex
    request.state.request_id = request_id
    started = perf_counter()
    response = await dispatch(request)
    response.headers['X-Request-ID'] = request_id
    route = getattr(request.scope.get('route'),'path',None)
    event = {
        'event': 'http_request',
        'request_id': request_id,
        'method': request.method if request.method in ('GET','HEAD','POST','PUT','PATCH','DELETE','OPTIONS') else 'OTHER',
        'route': route or 'unmatched',
        'status': response.status_code,
        'duration_ms': round((perf_counter()-started)*1000, 2),
        'timestamp': datetime.now(timezone.utc).isoformat(),
    }
    logger.log(logging.ERROR if response.status_code>=500 else logging.INFO,json.dumps(event))
    return response


def configure():
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter('%(message)s'))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
