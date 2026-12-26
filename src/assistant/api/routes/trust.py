"""UI M8: safety, control and trust.

    rules       GET /trust/rules, PUT /trust/rules (If-Match), POST /trust/rules/check, POST /trust/rules/test
    dry run     GET|PUT /trust/dry-run, GET /trust/would-do
    approvals   GET /approvals?status=, POST /approvals/{id}/approve, POST /approvals/{id}/deny
    audit       GET /audit?q=&actor=&decision=&since=&before_id=&limit=, POST /audit/verify
    privacy     GET /privacy/hidden, POST /privacy/hidden/{id}/unhide | hide
    alerts      GET /alerts, POST /alerts/{id}/dismiss
    your data   GET /data/summary, GET /data/export (a file), POST /data/erase {confirm: "ERASE"}

Live feed topics: "approval" (pending / approved / denied / expired), "audit" (added), "trust" (dry run).
"""

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from assistant.api.http import etag, json_response, parse_if_match
from assistant.api.security import require_token
from assistant.domain import utc_now


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Rule(Strict):
    id: str = ""
    who: str
    action: str
    where: str = "*"
    decision: str
    limit_usd: str | None = None


class RulesBody(Strict):
    rules: list[Rule] = Field(max_length=100)
    approval_timeout_seconds: int | None = None


class Sample(Strict):
    assistant: str = "general"
    action: str
    target: str = ""
    spent_today_usd: str | None = None


class RuleTest(Strict):
    rule: Rule
    sample: Sample


class DryRun(Strict):
    on: bool


class Erase(Strict):
    confirm: str


def build_trust_router() -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_token)])

    def trust(request: Request):
        return request.app.state.services.trust

    # ---------------- rules ----------------
    @router.get("/trust/rules", tags=["trust"], summary="Who may do what, where, and how much they may spend")
    def get_rules(request: Request):
        view = trust(request).view_rules()
        return json_response(200, view, {"ETag": etag(view["version"])})

    @router.put("/trust/rules", tags=["trust"], summary="Save the rules (all of them; needs If-Match)")
    def put_rules(request: Request, body: RulesBody, if_match: str | None = Header(default=None)):
        version = parse_if_match(if_match)
        view = trust(request).save_rules([r.model_dump() for r in body.rules], body.approval_timeout_seconds,
                                         version if isinstance(version, int) else None)
        return json_response(200, view, {"ETag": etag(view["version"])})

    @router.post("/trust/rules/check", tags=["trust"], summary="Is this rule valid? (field -> what is wrong)")
    def check_rule(request: Request, body: Rule):
        problems = trust(request).check_rule(body.model_dump())
        return json_response(200, {"ok": not problems, "problems": problems})

    @router.post("/trust/rules/test", tags=["trust"], summary="Try a rule (not saved) on a sample action")
    def test_rule(request: Request, body: RuleTest):
        return json_response(200, trust(request).test_rule(body.rule.model_dump(), body.sample.model_dump()))

    # ---------------- dry run ----------------
    @router.get("/trust/dry-run", tags=["trust"], summary="Is dry run on? (assistants say what they would do)")
    def get_dry_run(request: Request):
        return json_response(200, trust(request).dry_run())

    @router.put("/trust/dry-run", tags=["trust"], summary="Turn dry run on or off")
    def put_dry_run(request: Request, body: DryRun):
        return json_response(200, trust(request).set_dry_run(body.on))

    @router.get("/trust/would-do", tags=["trust"], summary="What assistants would have done during dry runs")
    def would_do(request: Request, limit: int = 50):
        return json_response(200, trust(request).would_do(min(max(limit, 1), 200)))

    # ---------------- approvals ----------------
    @router.get("/approvals", tags=["trust"], summary="Actions waiting for you (and decided ones)")
    def approvals(request: Request, status: str | None = None):
        return json_response(200, trust(request).approvals(status))

    @router.post("/approvals/{approval_id}/approve", tags=["trust"], summary="Approve this time: it is done now")
    def approve(request: Request, approval_id: str):
        return json_response(200, trust(request).decide_approval(approval_id, True))

    @router.post("/approvals/{approval_id}/deny", tags=["trust"], summary="Deny: nothing is done")
    def deny(request: Request, approval_id: str):
        return json_response(200, trust(request).decide_approval(approval_id, False))

    # ---------------- audit ----------------
    @router.get("/audit", tags=["trust"], summary="The audit record, newest first, in pages")
    def audit(request: Request, q: str = "", actor: str = "", decision: str = "", since: date | None = None,
              before_id: int | None = None, limit: int = 100):
        start = None
        if since is not None:
            zone = ZoneInfo(request.app.state.settings_provider().timezone)
            start = datetime.combine(since, time(0), zone)
        return json_response(200, trust(request).audit_page(q, actor, decision, start, before_id, limit))

    @router.post("/audit/verify", tags=["trust"], summary="Check that no entry was changed or removed")
    def verify(request: Request):
        return json_response(200, trust(request).verify())

    # ---------------- privacy ----------------
    @router.get("/privacy/hidden", tags=["trust"], summary="Personal details hidden before text left the machine")
    def hidden(request: Request):
        return json_response(200, trust(request).hidden_view())

    @router.post("/privacy/hidden/{item_id}/unhide", tags=["trust"], summary="Send this detail as written (if allowed)")
    def unhide(request: Request, item_id: str):
        return json_response(200, trust(request).set_hidden(item_id, True))

    @router.post("/privacy/hidden/{item_id}/hide", tags=["trust"], summary="Hide this detail again")
    def hide(request: Request, item_id: str):
        return json_response(200, trust(request).set_hidden(item_id, False))

    # ---------------- alerts ----------------
    @router.get("/alerts", tags=["trust"], summary="Unusual spend and unusual file access")
    def alerts(request: Request):
        return json_response(200, trust(request).alerts())

    @router.post("/alerts/{alert_id}/dismiss", tags=["trust"], summary="Seen it: stop showing this alert")
    def dismiss(request: Request, alert_id: str):
        trust(request).dismiss_alert(alert_id)
        return json_response(200, {"id": alert_id, "dismissed": True})

    # ---------------- your data ----------------
    @router.get("/data/summary", tags=["trust"], summary="How much is stored (shown before Erase)")
    def summary(request: Request):
        return json_response(200, trust(request).summary())

    @router.get("/data/export", tags=["trust"], summary="Everything stored, as one JSON file")
    def export(request: Request):
        service = trust(request)
        body = service.dumps(service.export())
        name = f"local-assistant-export-{utc_now().date().isoformat()}.json"
        return Response(body, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})

    @router.post("/data/erase", tags=["trust"], summary="Erase everything (type ERASE to confirm)")
    def erase(request: Request, body: Erase):
        return json_response(200, trust(request).erase(body.confirm))

    return router
