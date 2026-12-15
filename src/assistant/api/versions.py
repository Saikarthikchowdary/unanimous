"""API versions and the plan for phasing out old ones.

* /api/v2 - current. List answers are pages: {"items": [...], "count", "limit", "offset", "next_offset"}.
* /api/v1 - deprecated, still fully working. List answers are plain arrays. Every v1 answer carries
  Deprecation: true, a Sunset date and a Link to the v2 address, so scripts can notice in time.

Phase-out plan (also in docs/m3-design.md):
1. A new version is added next to the old one; both use the same services, so data stays the same.
2. The old version is marked deprecated with a Sunset date at least 6 months away.
3. Each deprecated call is recorded (observability, event "http.request" with api_version) so the
   user can see which of their scripts still use it.
4. After the Sunset date the old version answers 410 Gone with a message naming the new version.
"""

from datetime import date

CURRENT = 2
SUPPORTED = {1: {"status": "deprecated", "sunset": date(2027, 6, 30)}, 2: {"status": "current", "sunset": None}}


def version_of(path: str) -> int | None:
    for number in SUPPORTED:
        if path.startswith(f"/api/v{number}/") or path == f"/api/v{number}":
            return number
    return None


def deprecation_headers(number: int, path: str) -> dict:
    info = SUPPORTED[number]
    if info["status"] != "deprecated":
        return {}
    successor = path.replace(f"/api/v{number}", f"/api/v{CURRENT}", 1)
    return {"Deprecation": "true", "Sunset": info["sunset"].strftime("%a, %d %b %Y 00:00:00 GMT"),
            "Link": f'<{successor}>; rel="successor-version"'}


def is_past_sunset(number: int, today: date) -> bool:
    sunset = SUPPORTED[number]["sunset"]
    return sunset is not None and today > sunset


def describe() -> list[dict]:
    return [{"version": f"v{n}", "path": f"/api/v{n}", "status": i["status"],
             "sunset": i["sunset"].isoformat() if i["sunset"] else None} for n, i in SUPPORTED.items()]
