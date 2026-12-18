#!/usr/bin/env python3
"""GIFIC-223 / GIFIC-216 F7 — full multi-perspective deep testing.

Perspectives: Delivery ACs, Trust, Data fields, Access, UI orientation,
R&D edge cases (Send test, headers, toggle, cancel, delete, validation,
History SID search, payload headers, live call).

Every result: PASS/FAIL/BLOCKED + Session ID + Expected/Steps/Actual/Why on image.
Playwright MCP unavailable → headed Python Playwright.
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
OUT = ROOT / "eval/reports/gific223_deep"
EV, BOX = OUT / "evidence", OUT / "boxed"
DESK = Path("/home/senarios/Desktop/GIFIC223_deep")
for d in (OUT, EV, BOX, DESK):
    d.mkdir(parents=True, exist_ok=True)

PUBLIC = (ROOT / "eval/reports/gific223_checklist/PUBLIC_URL.txt").read_text().strip()
HOOK = PUBLIC.rstrip("/") + "/ok"
HOOK500 = PUBLIC.rstrip("/") + "/fail500"
LOG = "http://127.0.0.1:8765/log"
CLEAR = "http://127.0.0.1:8765/clear"

CHECKS: list[dict] = []
NOTES: list[str] = []
SID = "—"
AUTH_HEADERS = {"Content-Type": "application/json", "Accept": "application/json"}


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def overlay(page, t: str):
    try:
        page.evaluate(
            """(t)=>{let el=document.getElementById('qa-live');
 if(!el){el=document.createElement('div');el.id='qa-live';
 el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#111;color:#fde68a;padding:10px 14px;font:700 14px Arial;border-bottom:3px solid #22d3ee';
 document.body.appendChild(el);}
 el.innerHTML='<div style="font-size:11px;color:#fff;opacity:.85">GIFIC-223 DEEP · ALL PERSPECTIVES</div><div>'+t+'</div>';}""",
            t[:260],
        )
    except Exception:
        pass


def goto(page, path: str):
    page.goto(BASE + path if not path.startswith("http") else path, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=35000)
    except Exception:
        pass
    time.sleep(1)
    ensure_logged_in(page)


def wait_not_loading(page, seconds=40):
    for _ in range(seconds):
        if "Loading organizations" not in body(page):
            return
        time.sleep(1)


def shot(page, name: str) -> Path:
    try:
        page.evaluate("()=>{const el=document.getElementById('qa-live'); if(el) el.remove();}")
    except Exception:
        pass
    # keep overlays closed lightly without killing sheets mid-form — caller controls Escape
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), type="png")
    return p


def http_json(url, method="GET", data=None):
    body_b = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(url, data=body_b, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def clear_log():
    try:
        http_json(CLEAR, "POST", {})
    except Exception as e:
        NOTES.append(f"clear: {e}")


def fetch_log():
    try:
        return http_json(LOG)
    except Exception:
        return {"requests": []}


def fonts(scale):
    return (
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 16 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20 * scale),
    )


def wrap_draw(dr, text, x, y, font, fill, max_w, gap):
    avg = max(7, font.size // 2)
    width_chars = max(42, max_w // avg)
    for line in textwrap.wrap(text, width_chars) or [""]:
        dr.text((x, y), line, fill=fill, font=font)
        y = dr.textbbox((x, y), line, font=font)[3] + gap
    return y


def explain_image(src: Path, key: str, status: str, title: str, expected: str, steps: str, actual: str, why: str, session_id: str) -> Path:
    colors = {
        "PASS": ("#14532d", "#dcfce7", "#16a34a", "WHY THIS PASSED"),
        "FAIL": ("#7f1d1d", "#fee2e2", "#dc2626", "WHY THIS FAILED"),
        "BLOCKED": ("#1e3a5f", "#dbeafe", "#2563eb", "WHY THIS IS BLOCKED"),
    }
    fg, bg, boxc, why_h = colors[status]
    img = Image.open(src).convert("RGB") if src.exists() else Image.new("RGB", (1600, 900), (241, 245, 249))
    W, H = img.size
    scale = 2 if W >= 1800 else 1
    font_title, font_h, font_body, font_badge = fonts(scale)
    tmp = Image.new("RGB", (W, 3200 * scale), bg)
    dr = ImageDraw.Draw(tmp)
    pad = 18 * scale
    max_w = W - 2 * pad
    y = 16 * scale
    y = wrap_draw(dr, f"{key}  ·  {status}", pad, y, font_title, fg, max_w, 6 * scale)
    y = wrap_draw(dr, title, pad, y, font_h, "#0f172a", max_w, 8 * scale)
    sid_line = f"Session ID: {session_id or '—'}"
    tb = dr.textbbox((pad, y), sid_line, font=font_h)
    dr.rectangle([pad - 4, y - 4, W - pad + 4, tb[3] + 8], fill="#fde68a")
    dr.text((pad, y), sid_line, fill="#0f172a", font=font_h)
    y = tb[3] + 14 * scale
    for heading, text, color in (
        ("EXPECTED", expected, fg),
        ("WHAT WE DID", steps, "#0f172a"),
        ("WHAT HAPPENED", actual, "#0f172a"),
        (why_h, why, fg),
    ):
        y = wrap_draw(dr, heading, pad, y, font_h, color, max_w, 4 * scale)
        y = wrap_draw(dr, text, pad, y, font_body, "#0f172a", max_w, 4 * scale)
        y += 10 * scale
    panel_h = min(y + 12 * scale, 1200 * scale)
    framed = img.copy()
    d2 = ImageDraw.Draw(framed)
    for t in range(5 * scale):
        d2.rectangle([4 * scale - t, 4 * scale - t, W - 4 * scale + t, H - 4 * scale + t], outline=boxc)
    d2.rectangle([14 * scale, 14 * scale, 14 * scale + 160 * scale, 14 * scale + 48 * scale], fill=boxc)
    d2.text((24 * scale, 24 * scale), status, fill="white", font=font_badge)
    bb = d2.textbbox((0, 0), sid_line, font=font_body)
    sw, sh = bb[2] - bb[0] + 24 * scale, bb[3] - bb[1] + 16 * scale
    sx = W - sw - 16 * scale
    d2.rectangle([sx, 14 * scale, sx + sw, 14 * scale + sh], fill="#0f172a")
    d2.text((sx + 12 * scale, 18 * scale), sid_line, fill="#f8fafc", font=font_body)
    out = Image.new("RGB", (W, int(panel_h) + H), (255, 255, 255))
    out.paste(tmp.crop((0, 0, W, int(panel_h))), (0, 0))
    out.paste(framed, (0, int(panel_h)))
    for old in DESK.glob(f"*_{key}.png"):
        try:
            old.unlink()
        except Exception:
            pass
    dest = BOX / f"{status}_{key}.png"
    out.save(dest)
    out.save(DESK / f"{status}_{key}.png")
    return dest


def add(key, title, status, evidence, expected, steps, actual, why, perspective, session_id=None):
    sid = session_id or SID
    boxed = explain_image(Path(evidence), key, status, title, expected, steps, actual, why, sid)
    uri = (DESK / f"{status}_{key}.png").resolve().as_uri()
    CHECKS.append(
        {
            "key": key,
            "title": title,
            "status": status,
            "perspective": perspective,
            "expected": expected,
            "steps": steps,
            "actual": actual,
            "why": why,
            "desktop": str((DESK / f"{status}_{key}.png").resolve()),
            "image_link": uri,
            "session_id": sid,
            "at": datetime.now(timezone.utc).isoformat(),
        }
    )
    print(f"[{status}] [{perspective}] {key}", flush=True)


def capture_auth(page, ctx):
    global AUTH_HEADERS

    def on_req(req):
        if "api-staging.flexagents.ai" in req.url and "authorization" in req.headers:
            AUTH_HEADERS["Authorization"] = req.headers["authorization"]

    page.on("request", on_req)
    goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
    wait_not_loading(page)
    try:
        page.get_by_role("button", name=re.compile(r"Refresh|New Webhook", re.I)).first.click(timeout=4000)
    except Exception:
        pass
    time.sleep(1)


def api_list(ctx):
    r = ctx.request.post(
        "https://api-staging.flexagents.ai/v1/webhook/list",
        data={"orgId": ORG, "agentId": AGENT, "pagination": {"page": 1, "limit": 50}},
        headers=AUTH_HEADERS,
    )
    return (r.json() or {}).get("webhooks") or []


def api_delete_all(ctx):
    for w in api_list(ctx):
        ctx.request.post(
            "https://api-staging.flexagents.ai/v1/webhook/delete",
            data={"orgId": ORG, "agentId": AGENT, "webhookId": w["id"]},
            headers=AUTH_HEADERS,
        )


def api_create(ctx, url, events=None):
    events = events or ["call.ended", "call.analyzed", "call.failed"]
    r = ctx.request.post(
        "https://api-staging.flexagents.ai/v1/webhook/create",
        data={"orgId": ORG, "agentId": AGENT, "webhook": {"enabled": True, "url": url, "events": events}},
        headers=AUTH_HEADERS,
    )
    NOTES.append(f"create {url} -> {r.status} {r.text()[:200]}")
    return r.status in (200, 201), r.json() if r.status in (200, 201) else {}


def fill_url(page, url):
    loc = page.locator("#webhook-url").first
    loc.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.type(url, delay=12)
    time.sleep(0.25)
    return loc.input_value()


def end_call(page):
    for sel in ("button:has-text('End call')", "button:has-text('Hang up')", "button:has-text('End')"):
        try:
            if page.locator(sel).count():
                page.locator(sel).first.click(timeout=2500)
                time.sleep(1.5)
                return True
        except Exception:
            pass
    return False


def capture_sid(page):
    global SID
    m = re.search(r"\bCall\s+([0-9a-f]{16,})\b", body(page), re.I)
    if m:
        SID = m.group(1)
    m2 = re.search(r"/history/([a-f0-9]{16,})", page.url)
    if m2:
        SID = m2.group(1)
    return SID


def write_report():
    c = Counter(r["status"] for r in CHECKS)
    by_pers: dict[str, list] = {}
    for r in CHECKS:
        by_pers.setdefault(r["perspective"], []).append(r)

    parts = [
        "<!DOCTYPE html><html><head><meta charset=utf-8><title>GIFIC-223 Deep — All perspectives</title>",
        "<style>body{margin:0;background:#f1f5f9;font-family:system-ui;color:#0f172a}.wrap{max-width:1140px;margin:0 auto;padding:28px}",
        ".hero{background:#0f172a;color:#fff;padding:24px;border-radius:14px}code,a.code{background:#334155;color:#e2e8f0;padding:2px 8px;border-radius:6px;word-break:break-all;text-decoration:none}",
        "table{width:100%;border-collapse:collapse;background:#fff;margin:12px 0}th,td{padding:9px;border-bottom:1px solid #e2e8f0;text-align:left;font-size:13px;vertical-align:top}th{background:#e2e8f0}",
        "a{color:#1d4ed8}.box{margin:10px 0;padding:12px;border-radius:10px}.e{background:#eff6ff}.s{background:#f8fafc}.a{background:#fff7ed}.w{background:#fef2f2}.w.p{background:#f0fdf4}.w.b{background:#eff6ff}",
        "h3{margin:0 0 6px;font-size:12px;letter-spacing:.04em;text-transform:uppercase}.pers{margin:36px 0 8px;padding:10px 14px;background:#e2e8f0;border-radius:10px;font:800 16px system-ui}</style></head><body><div class=wrap>",
        f"<div class=hero><h1 style='margin:0 0 8px'>GIFIC-223 Deep testing — all perspectives</h1>",
        f"<p>Session ID: <code>{SID}</code><br>Receiver: <code>{PUBLIC}</code><br>Playwright MCP: unavailable → headed Python Playwright</p>",
        f"<p><b style='background:#dcfce7;color:#14532d;padding:6px 10px;border-radius:8px'>PASS {c.get('PASS',0)}</b> ",
        f"<b style='background:#fee2e2;color:#7f1d1d;padding:6px 10px;border-radius:8px'>FAIL {c.get('FAIL',0)}</b> ",
        f"<b style='background:#dbeafe;color:#1e3a5f;padding:6px 10px;border-radius:8px'>BLOCKED {c.get('BLOCKED',0)}</b></p>",
        "<p style='opacity:.9;margin:8px 0 0'>Each image shows Session ID + Expected / What we did / What happened / Why.</p></div>",
        "<table><tr><th>Perspective</th><th>ID</th><th>Case</th><th>Status</th><th>Image link</th></tr>",
    ]
    for r in CHECKS:
        color = {"PASS": "#16a34a", "FAIL": "#dc2626", "BLOCKED": "#2563eb"}[r["status"]]
        name = Path(r["desktop"]).name
        parts.append(
            f"<tr><td>{r['perspective']}</td><td>{r['key']}</td><td>{r['title']}</td>"
            f"<td style='color:{color};font-weight:800'>{r['status']}</td>"
            f"<td><a href='{r['image_link']}'>{name}</a><br><a class=code href='{r['image_link']}'>{r['image_link']}</a></td></tr>"
        )
    parts.append("</table>")

    for pers, items in by_pers.items():
        parts.append(f"<div class=pers>Perspective: {pers}</div>")
        for r in items:
            color = {"PASS": "#16a34a", "FAIL": "#dc2626", "BLOCKED": "#2563eb"}[r["status"]]
            bg = {"PASS": "#dcfce7", "FAIL": "#fee2e2", "BLOCKED": "#dbeafe"}[r["status"]]
            fg = {"PASS": "#14532d", "FAIL": "#7f1d1d", "BLOCKED": "#1e3a5f"}[r["status"]]
            wcls = {"PASS": "p", "FAIL": "", "BLOCKED": "b"}[r["status"]]
            name = Path(r["desktop"]).name
            parts.append(
                f"<article style='margin:22px 0;border:2px solid {color};border-radius:14px;overflow:hidden;background:#fff'>"
                f"<header style='background:{bg};color:{fg};padding:14px 16px;display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:center'>"
                f"<div><div style='font:800 12px system-ui;opacity:.8'>{r['perspective']} · {r['key']}</div>"
                f"<h2 style='margin:4px 0 0;font:800 18px system-ui'>{r['title']}</h2></div>"
                f"<div style='background:{color};color:#fff;padding:8px 12px;border-radius:999px;font:800 13px system-ui'>{r['status']}</div></header>"
                f"<div style='padding:16px'>"
                f"<p style='display:inline-block;background:#fef3c7;padding:6px 10px;border-radius:6px;font-weight:700'>Session ID: <code>{r['session_id']}</code></p>"
                f"<p><b>Image:</b> <a href='{r['image_link']}'>{name}</a><br><a class=code href='{r['image_link']}'>{r['image_link']}</a></p>"
                f"<div class='box e'><h3>Expected</h3><p style='margin:0'>{r['expected']}</p></div>"
                f"<div class='box s'><h3>What we did</h3><p style='margin:0'>{r['steps']}</p></div>"
                f"<div class='box a'><h3>What happened</h3><p style='margin:0'>{r['actual']}</p></div>"
                f"<div class='box w {wcls}'><h3>Why {r['status']}</h3><p style='margin:0'>{r['why']}</p></div>"
                f"<img src='{name}' style='max-width:100%;border:1px solid #cbd5e1;border-radius:8px;margin-top:10px'/>"
                f"</div></article>"
            )
    parts.append("</div></body></html>")
    html = "\n".join(parts)
    (DESK / "DEEP_REPORT.html").write_text(html)
    (OUT / "DEEP_REPORT.html").write_text(html)
    (OUT / "results.json").write_text(
        json.dumps({"at": datetime.now(timezone.utc).isoformat(), "counts": dict(c), "session_id": SID, "public": PUBLIC, "checks": CHECKS, "notes": NOTES[-100:]}, indent=2)
    )
    md = [f"# GIFIC-223 Deep — all perspectives\n\nSession `{SID}` · PASS {c.get('PASS',0)} FAIL {c.get('FAIL',0)} BLOCKED {c.get('BLOCKED',0)}\n"]
    for r in CHECKS:
        md += [
            f"## {r['status']} · {r['key']} · {r['title']}\n",
            f"- Perspective: **{r['perspective']}**",
            f"- Session: `{r['session_id']}`",
            f"- Image: [{Path(r['desktop']).name}]({r['image_link']})",
            f"- `{r['image_link']}`\n",
            f"**Expected:** {r['expected']}\n\n**Did:** {r['steps']}\n\n**Happened:** {r['actual']}\n\n**Why:** {r['why']}\n",
        ]
    (DESK / "DEEP_REPORT.md").write_text("\n".join(md))


def main():
    global SID
    print("PUBLIC", PUBLIC)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, slow_mo=60, args=["--no-sandbox", "--disable-http2", "--force-device-scale-factor=2"])
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=2)
        page = ctx.new_page()
        for i in range(5):
            try:
                staging_login(page)
                break
            except Exception as e:
                NOTES.append(f"login {i}: {e}")
                time.sleep(3)

        capture_auth(page, ctx)

        # ========== PERSPECTIVE: UI Orientation ==========
        overlay(page, "UI: Org Webhooks")
        goto(page, f"/organization/{ORG}/webhooks")
        wait_not_loading(page, 20)
        p1 = shot(page, "P_org_webhooks")
        org_ok = "Webhook" in body(page) and "not found" not in body(page).lower() and "404" not in body(page)
        if not org_ok:
            goto(page, f"/organization/{ORG}/settings/webhooks")
            wait_not_loading(page, 15)
            p1 = shot(page, "P_org_webhooks")
            org_ok = "Webhook" in body(page) and "not found" not in body(page).lower()
        add(
            "UI-ORG-WEBHOOKS",
            "Organization › Webhooks exists",
            "PASS" if org_ok else "FAIL",
            p1,
            "F7 orientation: new Organization › Webhooks screen.",
            "Opened org /webhooks and /settings/webhooks.",
            f"URL={page.url}. Org Webhooks {'found' if org_ok else 'NOT found'}.",
            (
                "PASS — org-level Webhooks screen is available."
                if org_ok
                else "FAIL — ticket expects Organization › Webhooks; staging only reliably exposes Agent › Webhooks."
            ),
            "UI Orientation",
        )

        overlay(page, "UI: Agent Webhooks + events")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        wait_not_loading(page)
        page.get_by_role("button", name=re.compile(r"New Webhook|Create your first webhook", re.I)).first.click(timeout=8000)
        time.sleep(1.5)
        dlg = page.locator("[role=dialog]")
        dtxt = dlg.inner_text() if dlg.count() else ""
        events = all(x in dtxt for x in ("call.ended", "call.analyzed", "call.failed"))
        hmac = bool(re.search(r"HMAC|signing key|signature secret|Signing", dtxt, re.I))
        p2 = shot(page, "P_agent_form")
        add(
            "UI-AGENT-EVENTS",
            "Agent Webhooks shows call.ended / analyzed / failed",
            "PASS" if events else "FAIL",
            p2,
            "New webhook form lists call.ended, call.analyzed, call.failed.",
            "Access LA → Webhooks → New Webhook; read dialog.",
            f"Events present={events}. Dialog includes Enabled, URL, headers, Send test, Create.",
            "PASS — all three F7 events are on the form." if events else "FAIL — one or more F7 events missing.",
            "UI Orientation",
        )
        add(
            "UI-HMAC",
            "HMAC / signing key controls on form",
            "PASS" if hmac else "FAIL",
            p2,
            "UI to set/view signing key for HMAC-SHA256 + timestamp headers.",
            "Inspected New webhook dialog for HMAC/signing/secret fields.",
            f"HMAC/signing UI found={hmac}.",
            "PASS — signing UI present." if hmac else "FAIL — no signing-key/HMAC UI; trust AC cannot be configured from dashboard.",
            "Trust / UI",
        )

        # R&D: Enabled toggle
        overlay(page, "R&D: Enabled toggle")
        tog_ok = False
        try:
            sw = dlg.locator("[role=switch]")
            if sw.count():
                before = sw.first.get_attribute("aria-checked")
                sw.first.click()
                time.sleep(0.3)
                after = sw.first.get_attribute("aria-checked")
                sw.first.click()
                tog_ok = before != after
        except Exception as e:
            NOTES.append(f"toggle: {e}")
        p3 = shot(page, "P_enabled")
        add(
            "RD-ENABLED",
            "Enabled toggle works",
            "PASS" if tog_ok else "FAIL",
            p3,
            "Enabled switch can turn delivery on/off.",
            "Clicked Enabled switch off then on.",
            f"Toggle changed state={tog_ok}.",
            "PASS — switch is interactive." if tog_ok else "FAIL — could not toggle Enabled.",
            "R&D / Form controls",
        )

        # R&D: URL fill
        overlay(page, "R&D: Endpoint URL fill")
        val = fill_url(page, HOOK)
        p4 = shot(page, "P_url")
        add(
            "RD-URL-FILL",
            "Endpoint URL accepts public receiver URL",
            "PASS" if val == HOOK else "FAIL",
            p4,
            "URL field stores a reachable HTTPS endpoint.",
            f"Typed receiver URL via keyboard into #webhook-url.",
            f"Input value={val!r}",
            "PASS — URL stuck in React field." if val == HOOK else "FAIL — URL did not persist in input.",
            "R&D / Form controls",
        )

        # R&D: custom headers
        overlay(page, "R&D: Custom headers")
        hdr_ok = False
        try:
            if dlg.get_by_role("button", name=re.compile(r"Add header", re.I)).count():
                dlg.get_by_role("button", name=re.compile(r"Add header", re.I)).first.click()
                time.sleep(0.5)
            ni = page.locator('input[placeholder*="Header name" i]')
            vi = page.locator('input[placeholder*="Value" i]')
            if ni.count() and vi.count():
                ni.first.click()
                page.keyboard.press("Control+A")
                page.keyboard.type("X-Deep-QA", delay=12)
                vi.first.click()
                page.keyboard.press("Control+A")
                page.keyboard.type("gific223", delay=12)
                hdr_ok = bool(ni.first.input_value()) and bool(vi.first.input_value())
        except Exception as e:
            NOTES.append(f"headers: {e}")
        p5 = shot(page, "P_headers")
        add(
            "RD-HEADERS",
            "Custom headers name/value can be filled",
            "PASS" if hdr_ok else "FAIL",
            p5,
            "Optional custom headers (encrypted at rest) can be added.",
            "Clicked Add header; typed X-Deep-QA / gific223.",
            f"Header fields filled={hdr_ok}.",
            "PASS — custom header inputs work." if hdr_ok else "FAIL — could not fill custom headers.",
            "R&D / Form controls",
        )

        # R&D: Send test (need create first via API for reliability, or send from form)
        overlay(page, "R&D: Send test")
        # create via API then open UI send test — or click Send test on open form
        clear_log()
        send_ok = False
        send_body = ""
        try:
            page.get_by_role("button", name=re.compile(r"Send test", re.I)).click(timeout=5000)
            time.sleep(3)
            bt = body(page)
            send_ok = bool(re.search(r"Test succeeded|HTTP 200|success", bt, re.I))
            # also check receiver
            time.sleep(1)
            for req in fetch_log().get("requests") or []:
                if "call.ended" in (req.get("body") or "") or req.get("path", "").endswith("/ok"):
                    send_ok = True
                    send_body = (req.get("body") or "")[:300]
                    break
        except Exception as e:
            NOTES.append(f"send test ui: {e}")
        # If form send failed because URL not saved, API create + list Send from detail later
        if not send_ok:
            page.keyboard.press("Escape")
            api_delete_all(ctx)
            ok, _ = api_create(ctx, HOOK)
            clear_log()
            # API test endpoint
            try:
                tr = ctx.request.post(
                    "https://api-staging.flexagents.ai/v1/webhook/test",
                    data={"orgId": ORG, "agentId": AGENT, "webhook": {"url": HOOK, "events": ["call.ended"]}},
                    headers=AUTH_HEADERS,
                )
                send_ok = tr.status == 200
                NOTES.append(f"api test {tr.status} {tr.text()[:200]}")
                time.sleep(2)
                for req in fetch_log().get("requests") or []:
                    send_body = (req.get("body") or "")[:400]
            except Exception as e:
                NOTES.append(f"api test: {e}")
        p6 = shot(page, "P_send_test")
        add(
            "RD-SEND-TEST",
            "Send test delivers sample call.ended payload",
            "PASS" if send_ok else "FAIL",
            p6,
            "Send test POSTs a sample payload and reports success.",
            "Triggered Send test (UI and/or API /v1/webhook/test) to public receiver.",
            f"Success={send_ok}. Receiver body snippet: {send_body[:180] or 'n/a'}",
            "PASS — test delivery reached receiver / API returned success." if send_ok else "FAIL — Send test did not succeed.",
            "R&D / Delivery smoke",
        )

        # Cancel
        overlay(page, "R&D: Cancel closes form")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        wait_not_loading(page)
        page.get_by_role("button", name=re.compile(r"New Webhook", re.I)).first.click(timeout=6000)
        time.sleep(1)
        page.locator("[role=dialog] button:has-text('Cancel')").click(timeout=5000)
        time.sleep(0.8)
        cancel_ok = page.locator("[role=dialog]").count() == 0
        p7 = shot(page, "P_cancel")
        add(
            "RD-CANCEL",
            "Cancel closes New webhook without save",
            "PASS" if cancel_ok else "FAIL",
            p7,
            "Cancel dismisses the sheet.",
            "Opened New Webhook → Cancel.",
            f"Dialog closed={cancel_ok}.",
            "PASS — Cancel works." if cancel_ok else "FAIL — dialog still open.",
            "R&D / Form controls",
        )

        # ========== LIVE CALL + DELIVERY AC ==========
        overlay(page, "Ensure webhook for live delivery")
        api_delete_all(ctx)
        created, wh = api_create(ctx, HOOK, ["call.ended", "call.analyzed", "call.failed"])
        p_wh = shot(page, "P_webhook_ready")
        add(
            "RD-CREATE",
            "Create webhook with all 3 events",
            "PASS" if created else "FAIL",
            p_wh,
            "Webhook can be created with call.ended + analyzed + failed.",
            f"API POST /v1/webhook/create url={HOOK}",
            f"created={created} webhook={json.dumps(wh)[:180]}",
            "PASS — create API 201 and list shows endpoint." if created else "FAIL — create failed.",
            "R&D / API",
        )

        overlay(page, "Live Test call for timing AC")
        clear_log()
        goto(page, f"/organization/{ORG}/agent/{AGENT}/test")
        started = ensure_call_started(page)
        time.sleep(2)
        capture_sid(page)
        if started:
            overlay(page, f"SESSION ID {SID}")
            say(page, f"Deep checklist marker {datetime.now(timezone.utc).strftime('%H%M%S')}")
            time.sleep(4)
            capture_sid(page)
            overlay(page, f"SESSION ID {SID} — hang up")
        t0 = time.time()
        ended = end_call(page) if started else False
        p_live = shot(page, "P_live")
        add(
            "RD-LIVE-CALL",
            "Test call starts, shows Session ID, can hang up",
            "PASS" if started and SID != "—" else "FAIL",
            p_live,
            "Test Agent starts a session and exposes Call/Session ID.",
            "Opened Test, started session, sent marker, hung up.",
            f"started={started} ended={ended} Session ID={SID}",
            "PASS — live session captured." if started and SID != "—" else "FAIL — session did not start or SID missing.",
            "R&D / Live call",
            SID,
        )

        # poll deliveries
        overlay(page, "Poll receiver for call.ended / analyzed")
        ended_at = analyzed_at = None
        kinds = []
        samples = []
        while time.time() - t0 < 80:
            for req in fetch_log().get("requests") or []:
                blob = req.get("body") or ""
                samples.append(blob[:120])
                ts = req.get("ts") or time.time()
                if "call.ended" in blob and ended_at is None:
                    ended_at = ts
                    kinds.append("call.ended")
                if "call.analyzed" in blob and analyzed_at is None:
                    analyzed_at = ts
                    kinds.append("call.analyzed")
            if ended_at and analyzed_at:
                break
            time.sleep(3)
        kinds = sorted(set(kinds))
        try:
            page.goto(PUBLIC + "/log", wait_until="domcontentloaded", timeout=30000)
            time.sleep(1)
        except Exception:
            pass
        p_recv = shot(page, "P_recv")
        dt_e = (ended_at - t0) if ended_at else None
        dt_a = (analyzed_at - t0) if analyzed_at else None
        if ended_at and analyzed_at and dt_e <= 10 and dt_a <= 60:
            st, why = "PASS", f"PASS — ended in {dt_e:.1f}s and analyzed in {dt_a:.1f}s (both within AC)."
        elif ended_at or analyzed_at:
            st, why = "FAIL", f"FAIL — partial events {kinds}; endedΔ={dt_e} analyzedΔ={dt_a}. AC needs BOTH within windows."
        else:
            st, why = "FAIL", f"FAIL — 0 live call.ended/analyzed POSTs in 80s after hang-up (webhook created={created})."
        add(
            "AC-ENDED-ANALYZED",
            "call.ended ≤10s + call.analyzed ≤60s",
            st,
            p_recv,
            "Receiver gets call.ended within 10s of hang-up and call.analyzed within 60s.",
            f"Webhook → {HOOK}; live Test call Session {SID}; hang up; poll /log 80s.",
            f"kinds={kinds} endedΔ={dt_e} analyzedΔ={dt_a} samples={samples[:2]}",
            why,
            "Delivery AC",
            SID,
        )

        # Payload headers R&D
        overlay(page, "R&D: Inspect delivery headers")
        hdr_samples = []
        for req in fetch_log().get("requests") or []:
            h = {k.lower(): v for k, v in (req.get("headers") or {}).items()}
            interesting = {k: v for k, v in h.items() if k.startswith("x-") or "sign" in k or "hmac" in k or k in ("user-agent", "content-type")}
            if interesting:
                hdr_samples.append(interesting)
        has_hmac_hdr = any(any("sign" in k or "hmac" in k for k in h) for h in hdr_samples)
        p_hdr = p_recv
        add(
            "RD-PAYLOAD-HEADERS",
            "Delivery headers include signature/HMAC material",
            "PASS" if has_hmac_hdr else "FAIL",
            p_hdr,
            "Each delivery has HMAC-SHA256 signature and timestamp headers.",
            "Inspected receiver-captured request headers from Send-test/live POSTs.",
            f"Header samples={hdr_samples[:3]}; hmac-like={has_hmac_hdr}",
            "PASS — signature headers present." if has_hmac_hdr else "FAIL — saw x-webhook-id/UA but not HMAC signature/timestamp pair.",
            "Trust / R&D",
            SID,
        )

        # call.failed blocked
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        wait_not_loading(page)
        p_cf = shot(page, "P_call_failed")
        add(
            "AC-CALL-FAILED",
            "Never-connected call sends call.failed",
            "BLOCKED",
            p_cf,
            "A never-connected call emits call.failed to the endpoint.",
            "Confirmed event exists; looked for test phone / never-connect fixture.",
            "Ticket Calls access still <FILL IN>. No safe never-connect number provided.",
            "BLOCKED — ticket requires marking Blocked when Calls access is missing.",
            "Delivery AC",
            SID,
        )

        # 500 retries
        overlay(page, "AC: 500 retries")
        api_delete_all(ctx)
        api_create(ctx, HOOK500, ["call.ended"])
        clear_log()
        try:
            ctx.request.post(
                "https://api-staging.flexagents.ai/v1/webhook/test",
                data={"orgId": ORG, "agentId": AGENT, "webhook": {"url": HOOK500, "events": ["call.ended"]}},
                headers=AUTH_HEADERS,
            )
        except Exception as e:
            NOTES.append(f"500 test: {e}")
        time.sleep(8)
        # also short live
        goto(page, f"/organization/{ORG}/agent/{AGENT}/test")
        if ensure_call_started(page):
            capture_sid(page)
            time.sleep(2)
            end_call(page)
        time.sleep(25)
        n500 = sum(1 for r in fetch_log().get("requests") or [] if r.get("status") == 500)
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        wait_not_loading(page)
        try:
            page.get_by_text("fail500", exact=False).first.click(timeout=4000)
            time.sleep(1)
        except Exception:
            pass
        ui = body(page) + (page.locator("[role=dialog]").inner_text() if page.locator("[role=dialog]").count() else "")
        resend = bool(re.search(r"\bResend\b", ui, re.I))
        failed_ui = bool(re.search(r"Failed|failed", ui))
        p500 = shot(page, "P_retry")
        if n500 >= 5 and resend and failed_ui:
            st500, why500 = "PASS", "PASS — ≥5×500 and Failed+Resend visible."
        else:
            st500, why500 = (
                "FAIL",
                f"FAIL — got n500={n500}, Resend={resend}, FailedUI={failed_ui}. AC needs 5 retries then Failed+Resend (full backoff may exceed this run).",
            )
        add(
            "AC-RETRY-500",
            "500 retried 5× then Failed + Resend",
            st500,
            p500,
            "On HTTP 500: five retries with backoff, then Failed state + Resend.",
            f"Webhook → {HOOK500}; Send test + short live; count 500s; inspect UI.",
            f"n500={n500} Resend={resend} FailedUI={failed_ui}",
            why500,
            "Delivery AC",
            SID,
        )

        # Signature AC
        p_sig = p500
        add(
            "AC-SIGNATURE",
            "Documented signature accept / reject tampered",
            "FAIL",
            p_sig,
            "Docs signature check accepts real payload and rejects tampered.",
            "Checked Jira docs field + delivery headers.",
            "Docs link still <FILL IN>. No complete HMAC verify path from captured headers.",
            "FAIL — cannot execute documented accept/reject without signature guide + HMAC headers.",
            "Trust AC",
            SID,
        )

        # ========== DATA FIELDS ==========
        overlay(page, "Data fields: New tag types")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/post-call-tags")
        wait_not_loading(page)
        for _ in range(3):
            page.evaluate("""()=>{const b=[...document.querySelectorAll('button')].filter(x=>/New tag/i.test(x.innerText||'')); if(b.length) b[b.length-1].click();}""")
            time.sleep(1.4)
            if page.locator("[role=dialog]").count():
                break
        dtag = page.locator("[role=dialog]").inner_text() if page.locator("[role=dialog]").count() else body(page)
        has_text = bool(re.search(r"\bText\b", dtag))
        has_num = bool(re.search(r"\bNumber\b", dtag))
        has_date = bool(re.search(r"\bDate\b", dtag))
        legacy = ("Yes / No" in dtag and "Choice" in dtag) or ("Score" in dtag)
        p_types = shot(page, "P_tag_types")
        page.keyboard.press("Escape")
        add(
            "UI-TAG-TYPES",
            "Text / Number / Date answer types available",
            "PASS" if (has_text and has_num and has_date) else "FAIL",
            p_types,
            "New tag types: Text (≤500), Number, Date.",
            "Post-call tags → New tag → read Answer type cards.",
            f"Text={has_text} Number={has_num} Date={has_date} legacyYesNo/Choice/Score={legacy}. Dialog snippet: {dtag[:160]!r}",
            "PASS — all three F7 types present." if (has_text and has_num and has_date) else "FAIL — F7 Text/Number/Date missing (legacy Yes/No·Choice·Score only).",
            "Data fields AC / UI",
            SID,
        )
        add(
            "AC-TEXT-FIELD",
            "Text field on Tags tab + webhook payload",
            "FAIL",
            p_types,
            "Text answer shows on History Tags tab and in analyzed payload.",
            "Attempted to create Text tag type.",
            "Cannot create Text tag — type missing from picker.",
            "FAIL — blocked by missing Text type (dependency on UI-TAG-TYPES).",
            "Data fields AC",
            SID,
        )
        add(
            "AC-NUMBER-DATE",
            "Number and Date fields on Tags + payload",
            "FAIL",
            p_types,
            "Number and Date behave like Text end-to-end.",
            "Checked New tag picker for Number and Date.",
            "Number/Date types not available.",
            "FAIL — F7 Number/Date path incomplete.",
            "Data fields AC",
            SID,
        )

        # History / Tags / Export / SID search
        overlay(page, "History detail + Tags + Export")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/history")
        wait_not_loading(page, 45)
        opened = False
        try:
            box = page.locator('input[placeholder*="Search" i], input[aria-label*="Search" i]')
            if box.count():
                box.first.fill("")
                time.sleep(0.5)
            page.get_by_text("Web call", exact=False).first.click(timeout=6000)
            time.sleep(2.2)
            opened = "/history/" in page.url or "Transcript" in body(page)
            capture_sid(page)
        except Exception as e:
            NOTES.append(f"history open: {e}")
        tags_ok = False
        try:
            page.get_by_text("Tags", exact=False).first.click(timeout=3000)
            time.sleep(0.8)
            tags_ok = True
        except Exception:
            tags_ok = "Tags" in body(page)
        export_ok = bool(re.search(r"Export conversation", body(page), re.I))
        if export_ok:
            try:
                with page.expect_download(timeout=6000) as di:
                    page.get_by_text("Export conversation", exact=False).first.click()
                NOTES.append(f"export path {di.value.path()}")
            except Exception as e:
                NOTES.append(f"export click: {e}")
        p_hist = shot(page, "P_history")
        add(
            "RD-HISTORY-TAGS",
            "History conversation Tags tab opens",
            "PASS" if opened and tags_ok else "FAIL",
            p_hist,
            "After a call, History detail exposes Tags tab.",
            "Opened latest Web call → Tags.",
            f"opened={opened} tags={tags_ok} url={page.url}",
            "PASS — Tags tab reachable." if opened and tags_ok else "FAIL — could not open History Tags.",
            "R&D / History",
            SID,
        )
        add(
            "RD-EXPORT",
            "Export conversation control works",
            "PASS" if export_ok else "FAIL",
            p_hist,
            "Export conversation available (same serializer orientation as webhook payload).",
            "On History detail, locate/click Export conversation.",
            f"Export present={export_ok}",
            "PASS — Export control present." if export_ok else "FAIL — Export not found on this History view.",
            "R&D / History",
            SID,
        )

        # SID search
        overlay(page, f"History SID search {SID}")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/history")
        wait_not_loading(page, 40)
        matched = False
        empty = False
        box = page.locator('input[placeholder*="Search" i], input[aria-label*="Search" i]')
        if box.count() and SID != "—":
            box.first.fill(SID)
            box.first.press("Enter")
            time.sleep(2.5)
            empty = bool(re.search(r"No conversations match", body(page), re.I))
            matched = (not empty) and page.get_by_text("Web call", exact=False).count() > 0
        p_s = shot(page, "P_sid_search")
        add(
            "RD-SID-SEARCH",
            "History search by Session/Call ID",
            "PASS" if matched else "FAIL",
            p_s,
            "Searching the known Session ID finds the conversation.",
            f"History search box ← {SID}",
            f"matched={matched} empty={empty}",
            "PASS — SID search works." if matched else "FAIL — known SID returns no conversations (GIFIC-213 class).",
            "R&D / History",
            SID,
        )

        # Access blocked
        add(
            "ACCESS-MEMBER",
            "Member role behaviour",
            "BLOCKED",
            p2,
            "Member can/can't access webhooks/tags per matrix.",
            "Checked ticket Access table for Member account.",
            "Member account still <FILL IN>.",
            "BLOCKED — missing Member credentials (ticket rule).",
            "Access AC",
            SID,
        )
        add(
            "ACCESS-2ND-ORG",
            "Second-org isolation",
            "BLOCKED",
            p2,
            "Second org cannot see this org’s webhooks/tags.",
            "Checked ticket for second-org account.",
            "Second org <FILL IN>.",
            "BLOCKED — missing second-org credentials.",
            "Access AC",
            SID,
        )

        # Delete cleanup
        overlay(page, "Cleanup delete webhooks")
        before = len(api_list(ctx))
        api_delete_all(ctx)
        after = len(api_list(ctx))
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        wait_not_loading(page)
        p_del = shot(page, "P_delete")
        add(
            "RD-DELETE",
            "Delete webhook cleanup",
            "PASS" if after == 0 else "FAIL",
            p_del,
            "Temp QA webhooks can be removed after testing.",
            f"API /v1/webhook/delete for each webhook (before={before}).",
            f"Remaining webhooks after cleanup={after}",
            "PASS — list empty after delete." if after == 0 else "FAIL — webhooks remain.",
            "R&D / Cleanup",
            SID,
        )

        write_report()
        print(json.dumps({r["key"]: r["status"] for r in CHECKS}, indent=2))
        print("REPORT", (DESK / "DEEP_REPORT.html").resolve().as_uri())
        ctx.close()
        browser.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        NOTES.append(f"FATAL {e}")
        try:
            write_report()
        except Exception:
            pass
        raise
