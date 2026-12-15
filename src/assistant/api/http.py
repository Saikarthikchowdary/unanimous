"""Small HTTP helpers shared by the routes: versions as ETags, If-Match, and safe retries.

Out-of-date copies (a browser tab left open for a week):
  * Every record answer carries  ETag: "<version>".
  * Changing or deleting needs   If-Match: "<version you read>"  (or "*" to overwrite on purpose).
    Missing -> 428. Out of date -> the M2 merge rule (409 only if the SAME field changed) for
    updates; 412 for deletes.

Retries (Aisha's script restarted half-way):
  * Any write may carry  Idempotency-Key: <any unique text, max 200 characters>.
  * The same key with the same request gets the first answer again (header Idempotent-Replayed: true)
    and the work is NOT done twice. The same key with a different request is refused (422).
"""

import hashlib
import json

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from assistant.api.errors import ApiError

KEPT_HEADERS = ("etag", "location")


def etag(version: int) -> str:
    return f'"{version}"'


def parse_if_match(value: str | None):
    """'"3"', 'W/"3"', '3' -> 3;  '*' -> '*';  missing -> None."""
    if value is None or not value.strip():
        return None
    text = value.strip()
    if text == "*":
        return "*"
    text = text.removeprefix("W/").strip().strip('"').removeprefix("v")
    if not text.isdigit():
        raise ApiError(400, "bad_request", 'If-Match must be the ETag you received, e.g. "3"')
    return int(text)


def json_response(status: int, content, headers: dict | None = None) -> JSONResponse:
    return JSONResponse(jsonable_encoder(content), status_code=status, headers=headers)


def idempotent(request: Request, body, action) -> JSONResponse:
    """Run action() -> (status, content, headers) at most once per Idempotency-Key."""
    key = request.headers.get("idempotency-key")
    if key is None:
        status, content, headers = action()
        return json_response(status, content, headers)
    if not 1 <= len(key) <= 200 or not key.isprintable():
        raise ApiError(400, "bad_request", "Idempotency-Key must be 1-200 printable characters")

    fingerprint = json.dumps([request.method, request.url.path, jsonable_encoder(body)], sort_keys=True,
                             ensure_ascii=False)
    request_hash = hashlib.sha256(fingerprint.encode()).hexdigest()
    store = request.app.state.services.store.idempotency
    state, saved = store.begin(key, request_hash)
    if state == "replay":
        headers = {**saved.get("headers", {}), "Idempotent-Replayed": "true"}
        return JSONResponse(saved["body"], status_code=saved["status_code"], headers=headers)
    if state == "mismatch":
        raise ApiError(422, "idempotency_key_reused",
                       "this Idempotency-Key was already used for a different request")
    if state == "in_progress":
        raise ApiError(409, "request_in_progress", "a request with this Idempotency-Key is still running",
                       headers={"Retry-After": "1"})
    try:
        status, content, headers = action()
    except BaseException:
        store.release(key)                       # failed: let a retry try again
        raise
    encoded = jsonable_encoder(content)
    kept = {k: v for k, v in (headers or {}).items() if k.lower() in KEPT_HEADERS}
    store.finish(key, status, encoded, kept)
    return JSONResponse(encoded, status_code=status, headers=headers)
