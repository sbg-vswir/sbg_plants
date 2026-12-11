import json
import logging
import time

from app.query import build_query, execute_query
from app.enum_config import get_frontend_key

logger = logging.getLogger("lambda_handler")
logger.setLevel(logging.WARNING)


_ENUMS_CACHE = None
_ENUMS_CACHED_AT = 0.0
# Short TTL: enum changes in the DB show up within a few minutes without a
# redeploy, while page loads still mostly skip the DB.
_CACHE_TTL_SECONDS = 300


def _load_enums():
    """
    Query Postgres's enum catalog (via query.py) and group the results into
    { frontend_key: [values...] }. Cached per warm Lambda container for
    _CACHE_TTL_SECONDS.
    """
    global _ENUMS_CACHE, _ENUMS_CACHED_AT
    if _ENUMS_CACHE is not None and time.monotonic() - _ENUMS_CACHED_AT < _CACHE_TTL_SECONDS:
        return _ENUMS_CACHE

    sql, params = build_query()
    rows = execute_query(sql, params)

    enums = {}
    for typname, label in rows:
        key = get_frontend_key(typname)
        if key is None:
            continue  # not whitelisted for the frontend — defensive, build_query already filters this
        enums.setdefault(key, []).append(label)

    _ENUMS_CACHE = enums
    _ENUMS_CACHED_AT = time.monotonic()
    return enums


def _respond(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, default=str),
    }


def lambda_handler(event, context):
    # Scheduled warm-up ping (EventBridge, every 5 min): keeps a container
    # initialized so user requests skip the cold start. Nothing else to do.
    if event.get("warmer"):
        return {"statusCode": 200, "body": "warm"}

    path        = (event.get("rawPath") or event.get("path") or "").rstrip("/")
    http_method = event.get("httpMethod", "GET").upper()

    logger.debug("Request: %s %s", http_method, path)

    if path == "/enums" and http_method == "GET":
        try:
            enums = _load_enums()
        except Exception as exc:
            logger.exception("Error loading enums")
            return _respond(500, {"error": f"Server error: {exc}"})
        return _respond(200, enums)

    return _respond(404, {"error": "Not found"})
