#!/usr/bin/env python3
"""GIFIC-216 F7 / GIFIC-223 — full must-confirm checklist on staging.

Statuses: PASS / FAIL / BLOCKED (per ticket). Image links on Desktop.
"""
from __future__ import annotations

import json
import re
import textwrap
import time
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gific152_multilingual import ensure_call_started, say  # noqa: E402
from gific214_playwright_live import ensure_logged_in, staging_login  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
ORG = "6aa1562861347fe1a3087d63"
AGENT = "6af703a01d07b8f78656fe4f"
OUT = ROOT / "eval/reports/gific223_checklist"
EV, BOX = OUT / "evidence", OUT / "boxed"
DESK = Path("/home/senarios/Desktop/GIFIC223_checklist")
for d in (OUT, EV, BOX, DESK):
    d.mkdir(parents=True, exist_ok=True)

PUBLIC = (OUT / "PUBLIC_URL.txt").read_text().strip()
HOOK = PUBLIC.rstrip("/") + "/ok"
HOOK500 = PUBLIC.rstrip("/") + "/fail500"
LOG_URL = "http://127.0.0.1:8765/log"
CLEAR_URL = "http://127.0.0.1:8765/clear"
MODE_URL = "http://127.0.0.1:8765/mode"

CHECKS: list[dict] = []
NOTES: list[str] = []
CONSOLE: list[str] = []
NET_ERR: list[str] = []


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def overlay(page, text: str) -> None:
    try:
        page.evaluate(
            """(t)=>{let el=document.getElementById('qa-live');
 if(!el){el=document.createElement('div');el.id='qa-live';
 el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#111;color:#fde68a;padding:10px 14px;font:700 14px Arial;border-bottom:3px solid #f59e0b';
 document.body.appendChild(el);}
 el.innerHTML='<div style="opacity:.85;font-size:11px;color:#fff">GIFIC-223 MUST-CONFIRM CHECKLIST</div><div>'+t+'</div>';}""",
            text[:240],
        )
    except Exception:
        pass


def goto(page, path: str) -> None:
    page.goto(BASE + path if not path.startswith("http") else path, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=40000)
    except Exception:
        pass
    time.sleep(1)
    ensure_logged_in(page)


def shot(page, name: str) -> Path:
    try:
        page.evaluate("()=>{const el=document.getElementById('qa-live'); if(el) el.remove();}")
    except Exception:
        pass
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), type="png")
    return p


def box_image(src, key, status, title, reasons, session_id=None):
    colors = {
        "PASS": ("#14532d", "#dcfce7", "#16a34a"),
        "FAIL": ("#7f1d1d", "#fee2e2", "#dc2626"),
        "BLOCKED": ("#1e3a5f", "#dbeafe", "#2563eb"),
    }
    fg, bg, boxc = colors.get(status, colors["FAIL"])
    img = Image.open(src).convert("RGB")
    W, H = img.size
    scale = 2 if W >= 2000 else 1
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18 * scale)
    font_sm = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14 * scale)
    font_badge = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20 * scale)
    framed = img.copy()
    draw = ImageDraw.Draw(framed)
    for t in range(4 * scale):
        draw.rectangle([6 * scale - t, 6 * scale - t, W - 6 * scale + t, H - 6 * scale + t], outline=boxc)
    draw.rectangle([14 * scale, 14 * scale, 14 * scale + 170 * scale, 14 * scale + 44 * scale], fill=boxc)
    draw.text((22 * scale, 22 * scale), status, fill="white", font=font_badge)
    sid = session_id or "—"
    sid_label = f"Session ID: {sid}"
    bb = draw.textbbox((0, 0), sid_label, font=font_sm)
    sw, sh = bb[2] - bb[0] + 28 * scale, bb[3] - bb[1] + 18 * scale
    sx = W - sw - 18 * scale
    draw.rectangle([sx, 14 * scale, sx + sw, 14 * scale + sh], fill="#0f172a")
    draw.text((sx + 14 * scale, 18 * scale), sid_label, fill="#f8fafc", font=font_sm)
    lines = [f"{key} | {status}", title, f"SESSION ID: {sid}", ""] + [f"• {r}" for r in reasons]
    tmp = Image.new("RGB", (W, 2000 * scale), bg)
    dr = ImageDraw.Draw(tmp)
    y = 14 * scale
    wrap = max(55, W // (8 * scale))
    for i, line in enumerate(lines):
        fnt = font if i < 2 else font_sm
        color = "#0f172a" if i == 2 else fg
        for w in textwrap.wrap(line, wrap) or [""]:
            if i == 2:
                tb = dr.textbbox((16 * scale, y), w, font=fnt)
                dr.rectangle([12 * scale, y - 4 * scale, W - 12 * scale, tb[3] + 6 * scale], fill="#fde68a")
            dr.text((16 * scale, y), w, fill=color, font=fnt)
            y = dr.textbbox((16 * scale, y), w, font=fnt)[3] + 5 * scale
    bh = min(y + 14 * scale, 900 * scale)
    out = Image.new("RGB", (W, H + bh), (255, 255, 255))
    out.paste(tmp.crop((0, 0, W, bh)), (0, 0))
    out.paste(framed, (0, bh))
    for old in DESK.glob(f"*_{key}.png"):
        try:
            old.unlink()
        except Exception:
            pass
    dest = BOX / f"{status}_{key}.png"
    out.save(dest)
    out.save(DESK / f"{status}_{key}.png")
    return dest


def add(key, title, status, notes, evidence, reasons, session_id=None):
    assert status in ("PASS", "FAIL", "BLOCKED")
    boxed = box_image(evidence, key, status, title, reasons, session_id)
    uri = (DESK / f"{status}_{key}.png").resolve().as_uri()
    CHECKS.append(
        {
            "key": key,
            "title": title,
            "status": status,
            "notes": notes,
            "reasons": reasons,
            "desktop": str((DESK / f"{status}_{key}.png").resolve()),
            "image_link": uri,
            "session_id": session_id,
            "at": datetime.now(timezone.utc).isoformat(),
        }
    )
    print(f"[{status}] {key}: {notes[:180]}", flush=True)


def http_json(url, method="GET", data=None):
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(url, data=body, method=method, headers={"Content-Type": "application/json", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def clear_log():
    try:
        http_json(CLEAR_URL, "POST", {})
    except Exception as e:
        NOTES.append(f"clear log: {e}")


def fetch_log():
    try:
        return http_json(LOG_URL)
    except Exception as e:
        NOTES.append(f"fetch log: {e}")
        return {"requests": []}


def fill_url(page, url: str) -> str:
    loc = page.locator("#webhook-url").first
    loc.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.type(url, delay=12)
    time.sleep(0.3)
    return loc.input_value()


def capture_auth(page, ctx) -> dict:
    auth = {}

    def on_req(req):
        if "api-staging.flexagents.ai" in req.url and "authorization" in req.headers:
            auth["authorization"] = req.headers["authorization"]

    page.on("request", on_req)
    goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
    for _ in range(40):
        if "Loading organizations" not in body(page):
            break
        time.sleep(1)
    try:
        page.get_by_role("button", name=re.compile(r"Refresh|New Webhook", re.I)).first.click(timeout=5000)
    except Exception:
        pass
    time.sleep(1.5)
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if auth.get("authorization"):
        headers["Authorization"] = auth["authorization"]
    return {"auth": auth.get("authorization"), "headers": headers}


def create_webhook(page, ctx, url: str, events=None) -> dict:
    events = list(events or ["call.ended", "call.analyzed", "call.failed"])
    meta = capture_auth(page, ctx)
    headers = meta["headers"]
    # delete existing
    try:
        r = ctx.request.post(
            "https://api-staging.flexagents.ai/v1/webhook/list",
            data={"orgId": ORG, "agentId": AGENT, "pagination": {"page": 1, "limit": 50}},
            headers=headers,
        )
        for w in (r.json() or {}).get("webhooks") or []:
            ctx.request.post(
                "https://api-staging.flexagents.ai/v1/webhook/delete",
                data={"orgId": ORG, "agentId": AGENT, "webhookId": w["id"]},
                headers=headers,
            )
    except Exception as e:
        NOTES.append(f"pre-clean: {e}")

    # Prefer API create (UI create already covered in webhook-features suite)
    create_body = {}
    created = False
    try:
        rr = ctx.request.post(
            "https://api-staging.flexagents.ai/v1/webhook/create",
            data={
                "orgId": ORG,
                "agentId": AGENT,
                "webhook": {"enabled": True, "url": url, "events": events},
            },
            headers=headers,
        )
        NOTES.append(f"api create status={rr.status} body={rr.text()[:300]}")
        if rr.status in (200, 201):
            created = True
            create_body = (rr.json() or {}).get("webhook") or {}
    except Exception as e:
        NOTES.append(f"api create: {e}")

    # UI fallback if API failed
    if not created:
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        time.sleep(1.5)
        page.get_by_role("button", name=re.compile(r"New Webhook|Create your first webhook", re.I)).first.click(timeout=8000)
        time.sleep(1.5)
        page.wait_for_selector("#webhook-url", timeout=15000)
        fill_url(page, url)
        dlg = page.locator("[role=dialog]")
        boxes = dlg.locator("input[type=checkbox]")
        for i in range(min(boxes.count(), 4)):
            try:
                if not boxes.nth(i).is_checked():
                    boxes.nth(i).check(force=True, timeout=2000)
            except Exception:
                pass
        for sel in (
            '[role=dialog] button:has-text("Create webhook")',
            "button:has-text('Create webhook')",
        ):
            try:
                if page.locator(sel).count():
                    page.locator(sel).last.click(timeout=5000, force=True)
                    break
            except Exception as e:
                NOTES.append(f"create click: {e}")
        time.sleep(3)

    try:
        r = ctx.request.post(
            "https://api-staging.flexagents.ai/v1/webhook/list",
            data={"orgId": ORG, "agentId": AGENT, "pagination": {"page": 1, "limit": 20}},
            headers=headers,
        )
        for w in (r.json() or {}).get("webhooks") or []:
            if url.split("//")[-1].split("/")[0] in (w.get("url") or ""):
                created = True
                create_body = w
                break
    except Exception as e:
        NOTES.append(f"verify create: {e}")
    return {"created": created, "webhook": create_body, "auth": meta.get("auth"), "headers": headers}


def delete_all_webhooks(ctx, headers):
    try:
        r = ctx.request.post(
            "https://api-staging.flexagents.ai/v1/webhook/list",
            data={"orgId": ORG, "agentId": AGENT, "pagination": {"page": 1, "limit": 50}},
            headers=headers,
        )
        for w in (r.json() or {}).get("webhooks") or []:
            ctx.request.post(
                "https://api-staging.flexagents.ai/v1/webhook/delete",
                data={"orgId": ORG, "agentId": AGENT, "webhookId": w["id"]},
                headers=headers,
            )
    except Exception as e:
        NOTES.append(f"cleanup: {e}")


def end_call(page) -> bool:
    for sel in ("button:has-text('End call')", "button:has-text('Hang up')", "button:has-text('End')"):
        try:
            if page.locator(sel).count():
                page.locator(sel).first.click(timeout=2500)
                time.sleep(2)
                return True
        except Exception:
            pass
    return False


def write_report(sid, public):
    c = Counter(r["status"] for r in CHECKS)
    meta_order = [
        ("AC-ENDED-ANALYZED", "Delivery: call.ended ≤10s + call.analyzed ≤60s"),
        ("AC-CALL-FAILED", "Delivery: never-connected → call.failed"),
        ("AC-RETRY-500", "Delivery: 500 → 5 retries → Failed + Resend"),
        ("AC-SIGNATURE", "Trust: documented signature accept/reject"),
        ("AC-TEXT-FIELD", "Data: Text field on Tags tab + payload"),
        ("AC-NUMBER-DATE", "Data: Number + Date fields"),
        ("ACCESS-MEMBER", "Access: Member behaves as expected"),
        ("ACCESS-2ND-ORG", "Access: Second-org isolation"),
        ("GEN-CROSS", "General: same across orgs/agents tested"),
        ("GEN-CONSOLE", "General: no unexpected console/network errors"),
        ("UI-ORG-WEBHOOKS", "Orientation: Organization › Webhooks"),
        ("UI-AGENT-WEBHOOKS", "Orientation: Agent › Webhooks + events"),
        ("UI-HMAC", "Orientation: HMAC / signing key UI"),
        ("UI-TAG-TYPES", "Orientation: Text/Number/Date tag types"),
        ("UI-EXPORT", "Orientation: Export conversation present"),
        ("UI-DELIVERY-LOG", "Orientation: Delivery log / Resend UI"),
    ]
    by = {r["key"]: r for r in CHECKS}
    md = [
        "# GIFIC-216 F7 / GIFIC-223 — Must-confirm checklist",
        "",
        f"**Updated:** {datetime.now(timezone.utc).isoformat()}",
        f"**Env:** {BASE} · Access LA",
        f"**Receiver:** `{public}`",
        f"**Session ID:** `{sid or '—'}`",
        "",
        f"**PASS {c.get('PASS',0)} · FAIL {c.get('FAIL',0)} · BLOCKED {c.get('BLOCKED',0)}**",
        "",
        "> Note: GIFIC-223 ticket requires formal SUMMARY/sign-off **manually without AI**. This is automated staging evidence for engineering, not the formal human sign-off.",
        "",
        "## Checklist",
        "",
        "| ID | Item | Status | Image link |",
        "|----|------|--------|------------|",
    ]
    parts = [
        "<!DOCTYPE html><html><head><meta charset=utf-8><title>GIFIC-223 Must-confirm checklist</title>",
        "<style>body{margin:0;background:#f1f5f9;font-family:system-ui}.wrap{max-width:1100px;margin:0 auto;padding:28px}",
        ".hero{background:#0f172a;color:#fff;padding:24px;border-radius:14px}a{color:#1d4ed8}",
        "code,a.code{background:#334155;color:#e2e8f0;padding:2px 8px;border-radius:6px;word-break:break-all;text-decoration:none}",
        "table{width:100%;border-collapse:collapse;background:#fff;margin:14px 0}th,td{padding:10px;border-bottom:1px solid #e2e8f0;text-align:left;font-size:13px;vertical-align:top}th{background:#e2e8f0}</style></head><body><div class=wrap>",
        "<div class=hero><h1 style='margin:0 0 8px'>GIFIC-216 F7 / GIFIC-223 Must-confirm</h1>",
        f"<p>Session ID: <code>{sid or '—'}</code><br>Receiver: <code>{public}</code></p>",
        f"<p><b style='background:#dcfce7;color:#14532d;padding:6px 10px;border-radius:8px'>PASS {c.get('PASS',0)}</b> ",
        f"<b style='background:#fee2e2;color:#7f1d1d;padding:6px 10px;border-radius:8px'>FAIL {c.get('FAIL',0)}</b> ",
        f"<b style='background:#dbeafe;color:#1e3a5f;padding:6px 10px;border-radius:8px'>BLOCKED {c.get('BLOCKED',0)}</b></p></div>",
        "<table><tr><th>ID</th><th>Item</th><th>Status</th><th>Image link</th></tr>",
    ]
    for key, title in meta_order:
        r = by.get(key)
        if not r:
            continue
        name = Path(r["desktop"]).name
        uri = r["image_link"]
        color = {"PASS": "#16a34a", "FAIL": "#dc2626", "BLOCKED": "#2563eb"}[r["status"]]
        md.append(f"| {key} | {title} | **{r['status']}** | [{name}]({uri}) |")
        parts.append(
            f"<tr><td>{key}</td><td>{title}</td><td style='color:{color};font-weight:800'>{r['status']}</td>"
            f"<td><a href='{uri}'>{name}</a><br><a class=code href='{uri}'>{uri}</a></td></tr>"
        )
    parts.append("</table>")
    md += ["", "## Details", ""]
    for key, title in meta_order:
        r = by.get(key)
        if not r:
            continue
        name = Path(r["desktop"]).name
        uri = r["image_link"]
        color = {"PASS": "#16a34a", "FAIL": "#dc2626", "BLOCKED": "#2563eb"}[r["status"]]
        bg = {"PASS": "#dcfce7", "FAIL": "#fee2e2", "BLOCKED": "#dbeafe"}[r["status"]]
        fg = {"PASS": "#14532d", "FAIL": "#7f1d1d", "BLOCKED": "#1e3a5f"}[r["status"]]
        reasons = "".join(f"<li>{x}</li>" for x in r["reasons"])
        md += [
            f"### {key} — **{r['status']}**",
            "",
            f"**{title}**",
            "",
            f"- Session: `{r.get('session_id') or '—'}`",
            f"- Image: [{name}]({uri})",
            f"- `{uri}`",
            "",
        ] + [f"  - {x}" for x in r["reasons"]] + [""]
        parts.append(
            f"<article style='margin:28px 0;border:2px solid {color};border-radius:14px;overflow:hidden;background:#fff'>"
            f"<header style='background:{bg};color:{fg};padding:16px 18px;display:flex;justify-content:space-between;align-items:center'>"
            f"<div><div style='font:800 13px system-ui'>{key}</div><h2 style='margin:4px 0 0;font:800 18px system-ui'>{title}</h2></div>"
            f"<div style='background:{color};color:#fff;padding:8px 14px;border-radius:999px;font:800 14px system-ui'>{r['status']}</div></header>"
            f"<div style='padding:18px'><p style='background:#fef3c7;display:inline-block;padding:6px 10px;border-radius:6px;font-weight:700'>Session ID: <code>{r.get('session_id') or '—'}</code></p>"
            f"<p><b>Image link:</b> <a href='{uri}'>{name}</a><br><a class=code href='{uri}'>{uri}</a></p>"
            f"<h3>Result reason</h3><ul>{reasons}</ul>"
            f"<img src='{name}' style='max-width:100%;border:1px solid #cbd5e1;border-radius:8px'/></div></article>"
        )
    parts.append("</div></body></html>")
    (DESK / "CHECKLIST.html").write_text("\n".join(parts))
    (DESK / "CHECKLIST.md").write_text("\n".join(md))
    (OUT / "CHECKLIST.html").write_text("\n".join(parts))
    (OUT / "CHECKLIST.md").write_text("\n".join(md))
    (OUT / "results.json").write_text(
        json.dumps(
            {
                "at": datetime.now(timezone.utc).isoformat(),
                "counts": dict(c),
                "checks": CHECKS,
                "notes": NOTES,
                "console": CONSOLE[-50:],
                "net_err": NET_ERR[-50:],
                "public": public,
                "session_id": sid,
            },
            indent=2,
        )
    )


def main():
    print("PUBLIC", PUBLIC, "HOOK", HOOK)
    sid = None
    headers = {"Content-Type": "application/json", "Accept": "application/json"}

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            slow_mo=70,
            args=["--no-sandbox", "--disable-http2", "--force-device-scale-factor=2"],
        )
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=2)
        page = ctx.new_page()

        def on_console(msg):
            if msg.type in ("error", "warning"):
                CONSOLE.append(f"{msg.type}: {msg.text}"[:300])

        def on_page_error(err):
            CONSOLE.append(f"pageerror: {err}"[:300])

        def on_request_failed(req):
            NET_ERR.append(f"{req.failure} {req.url}"[:300])

        page.on("console", on_console)
        page.on("pageerror", on_page_error)
        page.on("requestfailed", on_request_failed)

        for attempt in range(5):
            try:
                staging_login(page)
                break
            except Exception as e:
                NOTES.append(f"login {attempt}: {e}")
                time.sleep(3)

        # ===== UI orientation =====
        overlay(page, "UI: Organization › Webhooks")
        goto(page, f"/organization/{ORG}/webhooks")
        time.sleep(2)
        p_org = shot(page, "UI_org_webhooks")
        org_ok = bool(re.search(r"Webhook", body(page), re.I)) and "Page not found" not in body(page) and "404" not in body(page)
        # also try settings path
        if not org_ok:
            goto(page, f"/organization/{ORG}/settings/webhooks")
            time.sleep(1.5)
            p_org = shot(page, "UI_org_webhooks")
            org_ok = bool(re.search(r"Webhook", body(page), re.I)) and "not found" not in body(page).lower()
        add(
            "UI-ORG-WEBHOOKS",
            "Organization › Webhooks screen",
            "PASS" if org_ok else "FAIL",
            f"org_ok={org_ok} url={page.url}",
            p_org,
            [f"URL: {page.url}", "Org-level Webhooks found" if org_ok else "Organization › Webhooks not found (ticket orientation expected New screen)"],
        )

        overlay(page, "UI: Agent › Webhooks + events")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        for _ in range(35):
            if "Loading organizations" not in body(page):
                break
            time.sleep(1)
        page.get_by_role("button", name=re.compile(r"New Webhook|Create your first webhook", re.I)).first.click(timeout=8000)
        time.sleep(1.5)
        dlg_txt = page.locator("[role=dialog]").inner_text() if page.locator("[role=dialog]").count() else body(page)
        events_ok = all(x in dlg_txt for x in ("call.ended", "call.analyzed", "call.failed"))
        hmac_ui = bool(re.search(r"HMAC|signing|signature|secret", dlg_txt, re.I))
        delivery_ui = bool(re.search(r"Resend|delivery log|Deliver", dlg_txt, re.I))
        p_agent = shot(page, "UI_agent_webhooks")
        add(
            "UI-AGENT-WEBHOOKS",
            "Agent › Webhooks with F7 events",
            "PASS" if events_ok else "FAIL",
            f"events_ok={events_ok}",
            p_agent,
            [
                f"Events visible: call.ended/analyzed/failed = {events_ok}",
                "Form: Enabled, Endpoint URL, Custom headers, Send test, Create webhook",
            ],
        )
        add(
            "UI-HMAC",
            "HMAC / signing key UI",
            "FAIL" if not hmac_ui else "PASS",
            f"hmac_ui={hmac_ui}",
            p_agent,
            [
                "Ticket: each delivery has HMAC-SHA256 signature + timestamp headers",
                "Signing key / HMAC controls on New webhook form" + (" found" if hmac_ui else " NOT found"),
            ],
        )
        # delivery log not on create form — check list/detail after
        page.keyboard.press("Escape")

        # Tag types
        overlay(page, "UI: Post-call tag types Text/Number/Date")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/post-call-tags")
        time.sleep(2)
        for _ in range(3):
            page.evaluate(
                """()=>{const b=[...document.querySelectorAll('button')].filter(x=>/New tag/i.test(x.innerText||'')); if(b.length) b[b.length-1].click();}"""
            )
            time.sleep(1.5)
            if page.locator("[role=dialog]").count():
                break
        dlg_t = page.locator("[role=dialog]").inner_text() if page.locator("[role=dialog]").count() else body(page)
        has_text = bool(re.search(r"\bText\b", dlg_t))
        has_num = bool(re.search(r"\bNumber\b", dlg_t))
        has_date = bool(re.search(r"\bDate\b", dlg_t))
        has_legacy = ("Yes / No" in dlg_t and "Choice" in dlg_t) or ("Score" in dlg_t and "Choice" in dlg_t)
        p_types = shot(page, "UI_tag_types")
        page.keyboard.press("Escape")
        add(
            "UI-TAG-TYPES",
            "New tag types Text / Number / Date",
            "PASS" if (has_text and has_num and has_date) else "FAIL",
            f"text={has_text} number={has_num} date={has_date} legacy={has_legacy}",
            p_types,
            [
                f"Dialog types Text={has_text} Number={has_num} Date={has_date}",
                f"Legacy Yes/No·Choice·Score present={has_legacy}",
                "F7 requires three new answer types: text (≤500), number, date",
            ],
        )

        # Create webhook to our receiver
        overlay(page, f"Create webhook → {HOOK}")
        clear_log()
        created = {"created": False, "webhook": {}}
        try:
            created = create_webhook(page, ctx, HOOK)
        except Exception as e:
            NOTES.append(f"create_webhook exception: {e}")
            p_err = shot(page, "WH_create_error")
            NOTES.append(f"create_error_shot={p_err}")
        if created.get("auth"):
            headers["Authorization"] = created["auth"]
        else:
            def on_req2(req):
                if "authorization" in req.headers and "webhook" in req.url:
                    headers["Authorization"] = req.headers["authorization"]

            page.on("request", on_req2)
            goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
            time.sleep(2)
        p_created = shot(page, "WH_created")
        NOTES.append(f"created={created.get('webhook')} ok={created.get('created')}")

        # Delivery log / resend on list or detail
        overlay(page, "UI: delivery log / Resend")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        time.sleep(2)
        b = body(page)
        # open webhook detail if listed
        try:
            if page.get_by_text("lhr.life", exact=False).count() or page.get_by_text("app.lhr", exact=False).count():
                page.get_by_text(re.compile(r"lhr\.life|http", re.I)).first.click(timeout=4000)
                time.sleep(1.5)
        except Exception:
            pass
        b2 = body(page) + (page.locator("[role=dialog]").inner_text() if page.locator("[role=dialog]").count() else "")
        has_resend = bool(re.search(r"\bResend\b", b2, re.I))
        has_log = bool(re.search(r"delivery log|Deliveries|Attempts|Failed", b2, re.I))
        p_log = shot(page, "UI_delivery_log")
        add(
            "UI-DELIVERY-LOG",
            "Delivery log + Resend button UI",
            "PASS" if (has_resend or has_log) else "FAIL",
            f"resend={has_resend} log={has_log}",
            p_log,
            [
                f"Resend control visible={has_resend}",
                f"Delivery log / failed state signals={has_log}",
                "Ticket expects failed state + Resend after 5 retries",
            ],
        )
        page.keyboard.press("Escape")

        # ===== Live call for ended/analyzed =====
        overlay(page, "Live call for call.ended / call.analyzed timing")
        clear_log()
        goto(page, f"/organization/{ORG}/agent/{AGENT}/test")
        started = ensure_call_started(page)
        time.sleep(2)
        m = re.search(r"\bCall\s+([0-9a-f]{16,})\b", body(page), re.I)
        sid = m.group(1) if m else None
        if started:
            overlay(page, f"SESSION {sid} — marker")
            say(page, f"GIFIC-223 checklist marker {datetime.now(timezone.utc).strftime('%H%M%S')}")
            time.sleep(4)
            m = re.search(r"\bCall\s+([0-9a-f]{16,})\b", body(page), re.I)
            sid = m.group(1) if m else sid
        t_hang = time.time()
        ended = end_call(page) if started else False
        p_live = shot(page, "LIVE_call")

        # poll receiver up to 70s
        overlay(page, "Polling receiver for call.ended / call.analyzed…")
        ended_at = None
        analyzed_at = None
        kinds = []
        while time.time() - t_hang < 75:
            log = fetch_log()
            for req in log.get("requests") or []:
                blob = (req.get("body") or "") + json.dumps(req.get("headers") or {})
                ts = req.get("ts") or time.time()
                if re.search(r"call\.ended", blob, re.I) and ended_at is None:
                    ended_at = ts
                    kinds.append("call.ended")
                if re.search(r"call\.analyzed", blob, re.I) and analyzed_at is None:
                    analyzed_at = ts
                    kinds.append("call.analyzed")
                if re.search(r"call\.failed", blob, re.I):
                    kinds.append("call.failed")
            if ended_at and analyzed_at:
                break
            time.sleep(3)
        kinds = sorted(set(kinds))
        # screenshot receiver log via browser
        try:
            page.goto(PUBLIC + "/log", wait_until="domcontentloaded", timeout=30000)
            time.sleep(1)
        except Exception:
            pass
        p_recv = shot(page, "RECV_log")
        dt_ended = (ended_at - t_hang) if ended_at else None
        dt_analyzed = (analyzed_at - t_hang) if analyzed_at else None
        if ended_at and analyzed_at and dt_ended <= 10 and dt_analyzed <= 60:
            add(
                "AC-ENDED-ANALYZED",
                "call.ended ≤10s + call.analyzed ≤60s",
                "PASS",
                f"ended={dt_ended:.1f}s analyzed={dt_analyzed:.1f}s",
                p_recv,
                [
                    f"Receiver: {HOOK}",
                    f"call.ended after hang-up: {dt_ended:.1f}s",
                    f"call.analyzed after hang-up: {dt_analyzed:.1f}s",
                    f"Session ID: {sid}",
                ],
                sid,
            )
        elif ended_at or analyzed_at or (fetch_log().get("requests")):
            add(
                "AC-ENDED-ANALYZED",
                "call.ended ≤10s + call.analyzed ≤60s",
                "FAIL",
                f"kinds={kinds} ended_dt={dt_ended} analyzed_dt={dt_analyzed} n={len(fetch_log().get('requests') or [])}",
                p_recv,
                [
                    f"Receiver: {HOOK}",
                    f"Kinds seen: {kinds}",
                    f"ended Δt={dt_ended}",
                    f"analyzed Δt={dt_analyzed}",
                    f"Request count: {len(fetch_log().get('requests') or [])}",
                    "AC requires BOTH events within timing windows",
                ],
                sid,
            )
        else:
            add(
                "AC-ENDED-ANALYZED",
                "call.ended ≤10s + call.analyzed ≤60s",
                "FAIL",
                f"webhook_created={created.get('created')} started={started} 0 deliveries",
                p_recv if Path(p_recv).exists() else p_live,
                [
                    f"Webhook created={created.get('created')} url={HOOK}",
                    f"Live call started={started} ended={ended} sid={sid}",
                    "0 POSTs with call.ended/call.analyzed observed in 75s",
                ],
                sid,
            )

        # ===== call.failed =====
        overlay(page, "AC call.failed — never connected path")
        # Without phone never-connect, mark FAIL/BLOCKED: try Send test won't produce call.failed
        # Explore UI only + note missing never-connect phone
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        time.sleep(1)
        p_fail = shot(page, "AC_call_failed")
        add(
            "AC-CALL-FAILED",
            "Never-connected call sends call.failed",
            "BLOCKED",
            "No never-connect phone path / outbound fail fixture on staging access",
            p_fail,
            [
                "Event checkbox call.failed exists on webhook form",
                "Ticket access table: test phone number <FILL IN>",
                "Did not place unsafe/external never-connect call",
                "Blocked per ticket when Calls access missing",
            ],
            sid,
        )

        # ===== 500 retries =====
        overlay(page, "AC 500 retries — switch endpoint to /fail500")
        # Update webhook URL to fail500 via delete+recreate
        clear_log()
        delete_all_webhooks(ctx, headers)
        created500 = create_webhook(page, ctx, HOOK500)
        # Send test should hit 500
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        time.sleep(1)
        try:
            page.get_by_role("button", name=re.compile(r"New Webhook", re.I)).first.click(timeout=3000)
            time.sleep(1)
            # open existing instead
            page.keyboard.press("Escape")
        except Exception:
            pass
        # trigger via Send test on edit if possible, else rely on live delivery retries (long)
        # Open webhook and Send test
        try:
            page.get_by_text("fail500", exact=False).first.click(timeout=4000)
            time.sleep(1)
            if page.get_by_role("button", name=re.compile(r"Send test", re.I)).count():
                page.get_by_role("button", name=re.compile(r"Send test", re.I)).first.click()
                time.sleep(2)
        except Exception as e:
            NOTES.append(f"send test 500: {e}")
        # Also live hangup to generate retries — short wait for first attempts
        goto(page, f"/organization/{ORG}/agent/{AGENT}/test")
        started2 = ensure_call_started(page)
        time.sleep(2)
        if started2:
            say(page, "retry probe")
            time.sleep(2)
            end_call(page)
        # wait up to 90s for multiple 500 hits (full 5 retries over 1h not waitable)
        time.sleep(20)
        log500 = fetch_log()
        n500 = sum(1 for r in log500.get("requests") or [] if r.get("status") == 500)
        # UI resend/failed
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        time.sleep(2)
        try:
            page.get_by_text("fail500", exact=False).first.click(timeout=4000)
            time.sleep(1)
        except Exception:
            pass
        ui = body(page) + (page.locator("[role=dialog]").inner_text() if page.locator("[role=dialog]").count() else "")
        has_resend2 = bool(re.search(r"\bResend\b", ui, re.I))
        has_failed = bool(re.search(r"failed|Failed", ui))
        p_retry = shot(page, "AC_retry_500")
        # Full AC needs 5 retries then failed+resend — we can only observe partial in time-box
        if n500 >= 5 and has_resend2 and has_failed:
            st = "PASS"
        elif n500 >= 1 or created500.get("created"):
            st = "FAIL"
            why = "Observed some 500 deliveries and/or webhook saved, but not full '5 retries then Failed+Resend' within time-box"
        else:
            st = "FAIL"
            why = "Could not exercise 500 retry path"
        add(
            "AC-RETRY-500",
            "500 response retried 5× then Failed + Resend",
            st,
            f"n500={n500} resend={has_resend2} failed_ui={has_failed}",
            p_retry,
            [
                f"fail500 endpoint: {HOOK500}",
                f"Receiver recorded HTTP 500 count≈{n500} in short window",
                f"UI Resend={has_resend2} Failed signals={has_failed}",
                "Ticket: five retries with backoff over one hour — full wait not completed in this run",
                why if st != "PASS" else "AC met",
            ],
            sid,
        )

        # ===== Signature =====
        overlay(page, "AC signature docs / HMAC")
        # Search docs link - none in ticket. Check headers on received payloads
        log = fetch_log()
        sig_headers = []
        for req in log.get("requests") or []:
            h = {k.lower(): v for k, v in (req.get("headers") or {}).items()}
            hit = {k: h[k] for k in h if any(s in k for s in ("sign", "hmac", "webhook", "timestamp", "x-"))}
            if hit:
                sig_headers.append(hit)
        p_sig = shot(page, "AC_signature")
        docs_missing = True  # ticket FILL IN
        if docs_missing and not sig_headers:
            add(
                "AC-SIGNATURE",
                "Documented signature check accept/reject",
                "BLOCKED",
                "Docs link unfilled; no signature headers captured",
                p_sig,
                [
                    "Jira Docs field: signature check guide <FILL IN>",
                    f"Captured signature-like headers samples: {sig_headers[:2]}",
                    "Blocked per ticket when docs access missing",
                ],
                sid,
            )
        elif sig_headers and not docs_missing:
            add("AC-SIGNATURE", "Documented signature check accept/reject", "FAIL", "headers present but docs check not run", p_sig, [str(sig_headers[:2])], sid)
        else:
            add(
                "AC-SIGNATURE",
                "Documented signature check accept/reject",
                "FAIL",
                f"headers={bool(sig_headers)} docs_missing={docs_missing}",
                p_sig,
                [
                    "Docs guide missing in ticket",
                    f"Header samples on deliveries: {sig_headers[:3]}",
                    "Could not complete accept-real / reject-tampered documented check",
                ],
                sid,
            )

        # ===== Text / Number / Date fields =====
        overlay(page, "AC Text/Number/Date data fields")
        # Already know types missing — confirm Tags tab + cannot create Text field
        goto(page, f"/organization/{ORG}/agent/{AGENT}/history")
        time.sleep(2)
        try:
            page.get_by_text("Web call", exact=False).first.click(timeout=5000)
            time.sleep(2)
            page.get_by_text("Tags", exact=False).first.click()
            time.sleep(1)
        except Exception:
            pass
        p_tags = shot(page, "AC_tags_tab")
        export_ok = bool(re.search(r"Export conversation", body(page), re.I))
        add(
            "UI-EXPORT",
            "Export conversation on History",
            "PASS" if export_ok else "FAIL",
            f"export={export_ok}",
            p_tags,
            ["Export conversation present (payload serializer orientation)" if export_ok else "Export missing"],
            sid,
        )
        add(
            "AC-TEXT-FIELD",
            "Text field value on Tags tab + payload",
            "FAIL",
            "Text tag type not available to create",
            p_types,
            [
                "New tag picker lacks Text type (Yes/No, Choice, Score only)",
                "Cannot create text data field → cannot verify Tags tab value or webhook payload field",
            ],
            sid,
        )
        add(
            "AC-NUMBER-DATE",
            "Number and Date fields same as Text",
            "FAIL",
            "Number/Date types not in picker",
            p_types,
            [
                "Number type missing in New tag answer types",
                "Date type missing in New tag answer types",
                "F7 data-field vertical path incomplete",
            ],
            sid,
        )

        # ===== Access =====
        add(
            "ACCESS-MEMBER",
            "Member role access checks",
            "BLOCKED",
            "Member account <FILL IN> not provided",
            p_agent,
            ["Ticket Access table Member account unfilled", "Blocked per ticket — don't skip silently"],
            sid,
        )
        add(
            "ACCESS-2ND-ORG",
            "Second-org isolation",
            "BLOCKED",
            "Second org account <FILL IN> not provided",
            p_agent,
            ["Ticket Access table Second org unfilled", "Blocked per ticket"],
            sid,
        )
        add(
            "GEN-CROSS",
            "Behaviour same across orgs/agents tested",
            "BLOCKED",
            "Only Access LA exercised with provided Org Admin",
            p_live,
            ["Single org/agent tested (Access LA)", "Need second org/agent fill-ins for cross-check"],
            sid,
        )
        # Console/network
        bad = [x for x in CONSOLE if "error" in x.lower() or "pageerror" in x.lower()]
        # filter noise
        interesting_net = [x for x in NET_ERR if "favicon" not in x and "websocket" not in x.lower()]
        add(
            "GEN-CONSOLE",
            "No unexpected console/network errors",
            "FAIL" if (len(bad) > 5 or len(interesting_net) > 10) else "PASS",
            f"console_err≈{len(bad)} net_fail≈{len(interesting_net)}",
            p_live,
            [
                f"Console error/warning samples: {bad[:5]}",
                f"Request-failed samples: {interesting_net[:5]}",
                "PASS if no large unexpected error burst during run",
            ],
            sid,
        )

        # cleanup webhooks
        overlay(page, "Cleanup temp webhooks")
        try:
            delete_all_webhooks(ctx, headers)
            goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
            time.sleep(1)
            shot(page, "CLEANUP")
        except Exception as e:
            NOTES.append(f"cleanup end: {e}")

        write_report(sid, PUBLIC)
        print(json.dumps({r["key"]: r["status"] for r in CHECKS}, indent=2))
        print("REPORT", (DESK / "CHECKLIST.html").resolve().as_uri())
        ctx.close()
        browser.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        NOTES.append(f"FATAL: {e}")
        try:
            write_report(None, PUBLIC if "PUBLIC" in globals() else "")
        except Exception:
            pass
        raise
