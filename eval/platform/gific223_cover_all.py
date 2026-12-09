#!/usr/bin/env python3
"""GIFIC-216/223 — ONE minimal cover-all suite (no retests).

Single command covers every ticket area once:
  C1 Webhook lifecycle   (events + invalid URL + create + Send test + delete)
  C2 Live delivery AC    (live call + call.ended≤10s + call.analyzed≤60s)
  C3 Tags                (Text/Number/Date + History Tags tab)
  C4 History             (Export + Session ID search)
  C5 Retry AC            (500 → retries → Failed/Resend)
  C6 Security            (HTTPS + secret hygiene + HMAC)
  C7 Quality NFN         (perf + a11y + usability + stability)
  C8 Access gaps         (Member + call.failed) — BLOCKED if no creds/phone

Run:
  python3 eval/platform/gific223_cover_all.py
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
OUT = ROOT / "eval/reports/gific223_cover_all"
EV, BOX = OUT / "evidence", OUT / "boxed"
DESK = Path("/home/senarios/Desktop/GIFIC223_cover_all")
for d in (OUT, EV, BOX, DESK):
    d.mkdir(parents=True, exist_ok=True)

PUBLIC = (ROOT / "eval/reports/gific223_checklist/PUBLIC_URL.txt").read_text().strip()
HOOK = PUBLIC.rstrip("/") + "/ok"
HOOK500 = PUBLIC.rstrip("/") + "/fail500"
LOG = "http://127.0.0.1:8765/log"
CLEAR = "http://127.0.0.1:8765/clear"

CHECKS: list[dict] = []
NOTES: list[str] = []
CONSOLE: list[str] = []
SID = "—"
AUTH = {"Content-Type": "application/json", "Accept": "application/json"}
PERF: dict[str, float] = {}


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
 el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#0f172a;color:#fde68a;padding:10px 14px;font:700 14px Arial;border-bottom:3px solid #38bdf8';
 document.body.appendChild(el);}
 el.innerHTML='<div style="font-size:11px;color:#fff;opacity:.85">GIFIC-223 · COVER-ALL (minimal)</div><div>'+t+'</div>';}""",
            t[:260],
        )
    except Exception:
        pass


def goto(page, path: str):
    t0 = time.time()
    page.goto(BASE + path if not path.startswith("http") else path, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=35000)
    except Exception:
        pass
    time.sleep(0.8)
    ensure_logged_in(page)
    PERF[f"nav:{path}"] = time.time() - t0


def wait_ready(page, seconds=40):
    for _ in range(seconds):
        if "Loading organizations" not in body(page):
            return
        time.sleep(1)


def shot(page, name: str) -> Path:
    try:
        page.evaluate("()=>{const el=document.getElementById('qa-live'); if(el) el.remove();}")
    except Exception:
        pass
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), type="png")
    return p


def http_json(url, method="GET", data=None):
    b = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(url, data=b, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def clear_log():
    try:
        http_json(CLEAR, "POST", {})
    except Exception as e:
        NOTES.append(f"clear:{e}")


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


def explain_image(src, key, status, title, expected, steps, actual, why, suite, session_id):
    colors = {
        "PASS": ("#14532d", "#dcfce7", "#16a34a", "WHY THIS PASSED"),
        "FAIL": ("#7f1d1d", "#fee2e2", "#dc2626", "WHY THIS FAILED"),
        "BLOCKED": ("#1e3a5f", "#dbeafe", "#2563eb", "WHY THIS IS BLOCKED"),
    }
    fg, bg, boxc, why_h = colors[status]
    img = Image.open(src).convert("RGB") if Path(src).exists() else Image.new("RGB", (1600, 900), (241, 245, 249))
    W, H = img.size
    scale = 2 if W >= 1800 else 1
    font_title, font_h, font_body, font_badge = fonts(scale)
    tmp = Image.new("RGB", (W, 3400 * scale), bg)
    dr = ImageDraw.Draw(tmp)
    pad = 18 * scale
    max_w = W - 2 * pad
    y = 16 * scale
    y = wrap_draw(dr, f"{suite}  ·  {key}  ·  {status}", pad, y, font_title, fg, max_w, 6 * scale)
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
    panel_h = min(y + 12 * scale, 1250 * scale)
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


def add(key, title, status, evidence, expected, steps, actual, why, suite, category):
    boxed = explain_image(evidence, key, status, title, expected, steps, actual, why, suite, SID)
    uri = (DESK / f"{status}_{key}.png").resolve().as_uri()
    CHECKS.append(
        {
            "key": key,
            "title": title,
            "status": status,
            "suite": suite,
            "category": category,
            "expected": expected,
            "steps": steps,
            "actual": actual,
            "why": why,
            "desktop": str((DESK / f"{status}_{key}.png").resolve()),
            "image_link": uri,
            "session_id": SID,
            "at": datetime.now(timezone.utc).isoformat(),
        }
    )
    print(f"[{suite}/{status}] {key}", flush=True)


def capture_sid(page):
    global SID
    m = re.search(r"\bCall\s+([0-9a-f]{16,})\b", body(page), re.I)
    if m:
        SID = m.group(1)
    m2 = re.search(r"/history/([a-f0-9]{16,})", page.url)
    if m2:
        SID = m2.group(1)
    return SID


def fill_url(page, url):
    loc = page.locator("#webhook-url").first
    loc.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.type(url, delay=10)
    time.sleep(0.2)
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


def api_list(ctx):
    r = ctx.request.post(
        "https://api-staging.flexagents.ai/v1/webhook/list",
        data={"orgId": ORG, "agentId": AGENT, "pagination": {"page": 1, "limit": 50}},
        headers=AUTH,
    )
    return (r.json() or {}).get("webhooks") or []


def api_delete_all(ctx):
    for w in api_list(ctx):
        ctx.request.post(
            "https://api-staging.flexagents.ai/v1/webhook/delete",
            data={"orgId": ORG, "agentId": AGENT, "webhookId": w["id"]},
            headers=AUTH,
        )


def api_create(ctx, url, events=None):
    events = events or ["call.ended", "call.analyzed", "call.failed"]
    t0 = time.time()
    r = ctx.request.post(
        "https://api-staging.flexagents.ai/v1/webhook/create",
        data={"orgId": ORG, "agentId": AGENT, "webhook": {"enabled": True, "url": url, "events": events}},
        headers=AUTH,
    )
    PERF["api_create_ms"] = (time.time() - t0) * 1000
    NOTES.append(f"create {r.status} {r.text()[:180]}")
    return r.status in (200, 201), (r.json() if r.status in (200, 201) else {})


def write_report():
    c = Counter(r["status"] for r in CHECKS)
    parts = [
        "<!DOCTYPE html><html><head><meta charset=utf-8><title>GIFIC-223 Cover-All (minimal)</title>",
        "<style>body{margin:0;background:#f1f5f9;font-family:system-ui}.wrap{max-width:1140px;margin:0 auto;padding:28px}",
        ".hero{background:#0f172a;color:#fff;padding:24px;border-radius:14px}code,a.code{background:#334155;color:#e2e8f0;padding:2px 8px;border-radius:6px;word-break:break-all;text-decoration:none}",
        "table{width:100%;border-collapse:collapse;background:#fff;margin:12px 0}th,td{padding:9px;border-bottom:1px solid #e2e8f0;text-align:left;font-size:13px;vertical-align:top}th{background:#e2e8f0}",
        "a{color:#1d4ed8}.box{margin:10px 0;padding:12px;border-radius:10px}.e{background:#eff6ff}.s{background:#f8fafc}.a{background:#fff7ed}.w{background:#fef2f2}.w.p{background:#f0fdf4}.w.b{background:#eff6ff}",
        "h3{margin:0 0 6px;font-size:12px;letter-spacing:.04em;text-transform:uppercase}</style></head><body><div class=wrap>",
        "<div class=hero><h1 style='margin:0 0 8px'>GIFIC-223 — Cover-all (minimal, no retests)</h1>",
        f"<p>Session ID: <code>{SID}</code><br>Receiver: <code>{PUBLIC}</code><br>8 cases · every ticket area once</p>",
        f"<p><b style='background:#dcfce7;color:#14532d;padding:6px 10px;border-radius:8px'>PASS {c.get('PASS',0)}</b> ",
        f"<b style='background:#fee2e2;color:#7f1d1d;padding:6px 10px;border-radius:8px'>FAIL {c.get('FAIL',0)}</b> ",
        f"<b style='background:#dbeafe;color:#1e3a5f;padding:6px 10px;border-radius:8px'>BLOCKED {c.get('BLOCKED',0)}</b></p></div>",
        "<table><tr><th>ID</th><th>Area</th><th>Case</th><th>Status</th><th>Covers</th><th>Image</th></tr>",
    ]
    covers = {
        "C1-WEBHOOK-LIFECYCLE": "events · invalid URL · create · Send test · delete",
        "C2-LIVE-DELIVERY": "live call · Session ID · call.ended≤10s · call.analyzed≤60s",
        "C3-TAGS": "Text/Number/Date · History Tags tab",
        "C4-HISTORY": "Export · SID search",
        "C5-RETRY": "HTTP 500 · 5 retries · Failed/Resend",
        "C6-SECURITY": "HTTPS · no secret leak · HMAC signature",
        "C7-QUALITY": "perf · a11y · usability · console stability",
        "C8-ACCESS": "Member role · call.failed (phone)",
    }
    for r in CHECKS:
        color = {"PASS": "#16a34a", "FAIL": "#dc2626", "BLOCKED": "#2563eb"}[r["status"]]
        name = Path(r["desktop"]).name
        parts.append(
            f"<tr><td>{r['key']}</td><td>{r['category']}</td><td>{r['title']}</td>"
            f"<td style='color:{color};font-weight:800'>{r['status']}</td>"
            f"<td>{covers.get(r['key'],'')}</td>"
            f"<td><a href='{r['image_link']}'>{name}</a><br><a class=code href='{r['image_link']}'>{r['image_link']}</a></td></tr>"
        )
    parts.append("</table>")
    for r in CHECKS:
        color = {"PASS": "#16a34a", "FAIL": "#dc2626", "BLOCKED": "#2563eb"}[r["status"]]
        bg = {"PASS": "#dcfce7", "FAIL": "#fee2e2", "BLOCKED": "#dbeafe"}[r["status"]]
        fg = {"PASS": "#14532d", "FAIL": "#7f1d1d", "BLOCKED": "#1e3a5f"}[r["status"]]
        wcls = {"PASS": "p", "FAIL": "", "BLOCKED": "b"}[r["status"]]
        name = Path(r["desktop"]).name
        parts.append(
            f"<article style='margin:22px 0;border:2px solid {color};border-radius:14px;overflow:hidden;background:#fff'>"
            f"<header style='background:{bg};color:{fg};padding:14px 16px;display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:center'>"
            f"<div><div style='font:800 12px system-ui;opacity:.8'>{r['suite']} · {r['category']} · {r['key']}</div>"
            f"<h2 style='margin:4px 0 0;font:800 18px system-ui'>{r['title']}</h2>"
            f"<div style='margin-top:6px;opacity:.85;font:600 12px system-ui'>Covers: {covers.get(r['key'],'')}</div></div>"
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
    (DESK / "COVER_ALL_REPORT.html").write_text(html)
    (OUT / "COVER_ALL_REPORT.html").write_text(html)
    (OUT / "results.json").write_text(
        json.dumps(
            {
                "at": datetime.now(timezone.utc).isoformat(),
                "counts": dict(c),
                "session_id": SID,
                "public": PUBLIC,
                "perf": PERF,
                "checks": CHECKS,
                "notes": NOTES[-80:],
                "console": CONSOLE[-40:],
            },
            indent=2,
        )
    )


def main():
    global SID, AUTH
    print("PUBLIC", PUBLIC)
    print("COVER-ALL: 8 minimal cases, every ticket area once")
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False, slow_mo=50, args=["--no-sandbox", "--disable-http2", "--force-device-scale-factor=2"]
        )
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=2)
        page = ctx.new_page()

        def on_console(msg):
            if msg.type in ("error", "warning"):
                CONSOLE.append(f"{msg.type}:{msg.text}"[:240])

        page.on("console", on_console)

        def on_req(req):
            if "api-staging.flexagents.ai" in req.url and "authorization" in req.headers:
                AUTH["Authorization"] = req.headers["authorization"]

        page.on("request", on_req)

        for i in range(5):
            try:
                staging_login(page)
                break
            except Exception as e:
                NOTES.append(f"login {i}:{e}")
                time.sleep(3)

        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        wait_ready(page)

        # ---------- C1 Webhook lifecycle ----------
        overlay(page, "C1: webhook lifecycle")
        page.get_by_role("button", name=re.compile(r"New Webhook|Create your first webhook", re.I)).first.click(timeout=8000)
        time.sleep(1.4)
        dtxt = page.locator("[role=dialog]").inner_text() if page.locator("[role=dialog]").count() else ""
        events_ok = all(x in dtxt for x in ("call.ended", "call.analyzed", "call.failed"))
        bad = fill_url(page, "not-a-url")
        try:
            page.locator("[role=dialog] button:has-text('Create webhook')").click(timeout=4000)
            time.sleep(1.0)
        except Exception:
            pass
        still_open = page.locator("[role=dialog]").count() > 0
        invalid_ok = still_open or bool(re.search(r"invalid|required|must|URL", body(page), re.I))
        page.keyboard.press("Escape")
        api_delete_all(ctx)
        clear_log()
        created, _ = api_create(ctx, HOOK)
        t0 = time.time()
        tr = ctx.request.post(
            "https://api-staging.flexagents.ai/v1/webhook/test",
            data={"orgId": ORG, "agentId": AGENT, "webhook": {"url": HOOK, "events": ["call.ended"]}},
            headers=AUTH,
        )
        PERF["api_test_ms"] = (time.time() - t0) * 1000
        time.sleep(2)
        got = any("call.ended" in (r.get("body") or "") for r in fetch_log().get("requests") or [])
        api_delete_all(ctx)
        left = api_list(ctx)
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        wait_ready(page)
        p = shot(page, "C1")
        c1_ok = events_ok and invalid_ok and created and (tr.status == 200 or got) and len(left) == 0
        add(
            "C1-WEBHOOK-LIFECYCLE",
            "Webhook create → Send test → delete (with events + URL validation)",
            "PASS" if c1_ok else "FAIL",
            p,
            "Events present; invalid URL rejected; create+Send test delivers; delete empties list.",
            "Open New Webhook → check events → try bad URL → API create/test/delete.",
            f"events={events_ok} invalid={invalid_ok} created={created} test={tr.status} got={got} remaining={len(left)}",
            "PASS — full webhook lifecycle OK." if c1_ok else "FAIL — lifecycle step failed.",
            "FUNCTIONAL",
            "Webhooks",
        )

        # ---------- C2 Live delivery AC ----------
        overlay(page, "C2: live delivery AC")
        api_create(ctx, HOOK)
        clear_log()
        goto(page, f"/organization/{ORG}/agent/{AGENT}/test")
        started = ensure_call_started(page)
        time.sleep(2)
        capture_sid(page)
        if started:
            overlay(page, f"SESSION ID {SID}")
            say(page, f"CoverAll marker {datetime.now(timezone.utc).strftime('%H%M%S')}")
            time.sleep(3)
            capture_sid(page)
        t_hang = time.time()
        ended = end_call(page) if started else False
        while time.time() - t_hang < 80:
            log = fetch_log().get("requests") or []
            ended_at = analyzed_at = None
            for req in log:
                blob = req.get("body") or ""
                ts = req.get("ts") or time.time()
                is_test = bool(re.search(r'"test"\s*:\s*true', blob, re.I))
                if re.search(r"call\.ended", blob) and not is_test and ended_at is None:
                    ended_at = ts
                if re.search(r"call\.analyzed", blob) and not is_test and analyzed_at is None:
                    analyzed_at = ts
            if ended_at and analyzed_at:
                break
            time.sleep(3)
        ended_at = analyzed_at = None
        live_events = []
        for req in fetch_log().get("requests") or []:
            blob = req.get("body") or ""
            ts = req.get("ts") or time.time()
            is_test = bool(re.search(r'"test"\s*:\s*true', blob, re.I))
            if re.search(r"call\.ended", blob) and not is_test:
                live_events.append(("call.ended", ts))
                if ended_at is None:
                    ended_at = ts
            if re.search(r"call\.analyzed", blob) and not is_test:
                live_events.append(("call.analyzed", ts))
                if analyzed_at is None:
                    analyzed_at = ts
        try:
            page.goto(PUBLIC + "/log", wait_until="domcontentloaded", timeout=30000)
            time.sleep(1)
        except Exception:
            pass
        p = shot(page, "C2")
        dt_e = (ended_at - t_hang) if ended_at else None
        dt_a = (analyzed_at - t_hang) if analyzed_at else None
        c2_ok = started and SID != "—" and ended_at and analyzed_at and dt_e <= 10 and dt_a <= 60
        add(
            "C2-LIVE-DELIVERY",
            "Live call delivers call.ended ≤10s and call.analyzed ≤60s",
            "PASS" if c2_ok else "FAIL",
            p,
            "Test call ends with Session ID; live webhooks arrive in AC windows.",
            f"Create webhook → start call → hang up Session {SID} → poll 80s.",
            f"started={started} ended={ended} SID={SID} events={live_events} endedΔ={dt_e} analyzedΔ={dt_a}",
            "PASS — live delivery AC met." if c2_ok else f"FAIL — live delivery miss (events={live_events}).",
            "FUNCTIONAL",
            "Delivery AC",
        )

        # ---------- C3 Tags ----------
        overlay(page, "C3: tags")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/post-call-tags")
        wait_ready(page)
        for _ in range(3):
            page.evaluate(
                """()=>{const b=[...document.querySelectorAll('button')].filter(x=>/New tag/i.test(x.innerText||'')); if(b.length) b[b.length-1].click();}"""
            )
            time.sleep(1.2)
            if page.locator("[role=dialog]").count():
                break
        dtag = page.locator("[role=dialog]").inner_text() if page.locator("[role=dialog]").count() else ""
        types_ok = all(bool(re.search(rf"\b{x}\b", dtag)) for x in ("Text", "Number", "Date"))
        page.keyboard.press("Escape")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/history")
        wait_ready(page, 45)
        opened = tags_tab = False
        try:
            page.get_by_text("Web call", exact=False).first.click(timeout=6000)
            time.sleep(2)
            opened = True
            capture_sid(page)
        except Exception as e:
            NOTES.append(f"hist:{e}")
        try:
            page.get_by_text("Tags", exact=False).first.click(timeout=3000)
            tags_tab = True
            time.sleep(0.5)
        except Exception:
            tags_tab = "Tags" in body(page)
        export_ok = bool(re.search(r"Export conversation", body(page), re.I))
        p = shot(page, "C3")
        c3_ok = types_ok and opened and tags_tab
        add(
            "C3-TAGS",
            "Text/Number/Date tag types + History Tags tab",
            "PASS" if c3_ok else "FAIL",
            p,
            "F7 tag types exist; conversation Tags tab opens.",
            "Post-call tags → New tag; History → latest call → Tags.",
            f"types={types_ok} opened={opened} tags_tab={tags_tab} snippet={dtag[:120]!r}",
            "PASS — tags covered." if c3_ok else "FAIL — missing F7 types and/or Tags tab.",
            "FUNCTIONAL",
            "Data fields",
        )

        # ---------- C4 History ----------
        overlay(page, "C4: history export + SID search")
        # export already observed on open detail above
        goto(page, f"/organization/{ORG}/agent/{AGENT}/history")
        wait_ready(page, 40)
        matched = empty = False
        box = page.locator('input[placeholder*="Search" i], input[aria-label*="Search" i]')
        if box.count() and SID != "—":
            box.first.fill(SID)
            box.first.press("Enter")
            time.sleep(2.3)
            empty = bool(re.search(r"No conversations match", body(page), re.I))
            matched = (not empty) and page.get_by_text("Web call", exact=False).count() > 0
        p = shot(page, "C4")
        c4_ok = export_ok and matched
        add(
            "C4-HISTORY",
            "Export conversation + search by Session ID",
            "PASS" if c4_ok else "FAIL",
            p,
            "Export control on detail; SID search finds the call.",
            f"Check Export on detail; search History for {SID}.",
            f"export={export_ok} matched={matched} empty={empty}",
            "PASS — History export + SID search OK." if c4_ok else "FAIL — Export and/or SID search broken.",
            "FUNCTIONAL",
            "History",
        )

        # ---------- C5 Retry ----------
        overlay(page, "C5: retry AC")
        api_delete_all(ctx)
        api_create(ctx, HOOK500, ["call.ended"])
        clear_log()
        ctx.request.post(
            "https://api-staging.flexagents.ai/v1/webhook/test",
            data={"orgId": ORG, "agentId": AGENT, "webhook": {"url": HOOK500, "events": ["call.ended"]}},
            headers=AUTH,
        )
        time.sleep(12)
        n500 = sum(1 for r in fetch_log().get("requests") or [] if r.get("status") == 500)
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        wait_ready(page)
        resend = bool(re.search(r"\bResend\b", body(page), re.I))
        p = shot(page, "C5")
        c5_ok = n500 >= 5 and resend
        add(
            "C5-RETRY",
            "500 response retried 5× then Failed/Resend",
            "PASS" if c5_ok else "FAIL",
            p,
            "Receiver 500 → five retries → Failed with Resend.",
            f"Point webhook at {HOOK500}; Send test; count 500s; check UI.",
            f"n500={n500} Resend={resend}",
            "PASS — retry AC met." if c5_ok else f"FAIL — n500={n500}, Resend={resend} (full 1h backoff not waited).",
            "FUNCTIONAL",
            "Reliability AC",
        )

        # ---------- C6 Security ----------
        overlay(page, "C6: security")
        page.get_by_role("button", name=re.compile(r"New Webhook", re.I)).first.click(timeout=6000)
        time.sleep(1)
        dsec = page.locator("[role=dialog]").inner_text() if page.locator("[role=dialog]").count() else body(page)
        https_ok = page.url.startswith("https://") and HOOK.startswith("https://")
        no_leak = not bool(re.search(r"password|private key|api[_-]?key\s*[:=]", dsec, re.I))
        hmac_ui = bool(re.search(r"HMAC|signing|signature secret", dsec, re.I))
        has_sig = False
        for req in fetch_log().get("requests") or []:
            h = {k.lower(): v for k, v in (req.get("headers") or {}).items()}
            if any("sign" in k or "hmac" in k for k in h):
                has_sig = True
        p = shot(page, "C6")
        page.keyboard.press("Escape")
        c6_ok = https_ok and no_leak and (hmac_ui or has_sig)
        add(
            "C6-SECURITY",
            "HTTPS + no secret leak + HMAC signature",
            "PASS" if c6_ok else "FAIL",
            p,
            "Transport HTTPS; form hides secrets; deliveries signed HMAC-SHA256.",
            "Inspect webhook form + receiver headers from deliveries.",
            f"https={https_ok} no_leak={no_leak} hmac_ui={hmac_ui} sig_headers={has_sig}",
            "PASS — security AC covered." if c6_ok else "FAIL — HMAC missing and/or transport/hygiene issue.",
            "NON-FUNCTIONAL",
            "Security",
        )

        # ---------- C7 Quality NFN ----------
        overlay(page, "C7: quality NFN")
        api_delete_all(ctx)
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        wait_ready(page)
        t_wh = PERF.get(f"nav:/organization/{ORG}/agent/{AGENT}/webhooks", 99)
        t_test = PERF.get(f"nav:/organization/{ORG}/agent/{AGENT}/test", 99)
        create_ms = PERF.get("api_create_ms", 9999)
        test_ms = PERF.get("api_test_ms", 9999)
        perf_ok = t_wh < 12 and t_test < 12 and create_ms < 5000 and test_ms < 5000
        empty_help = bool(re.search(r"No webhooks configured|Create your first webhook|Register an HTTP endpoint", body(page), re.I))
        page.get_by_role("button", name=re.compile(r"New Webhook|Create your first webhook", re.I)).first.click(timeout=6000)
        time.sleep(1)
        dlg = page.locator("[role=dialog]")
        a11y_ok = (
            dlg.count() > 0
            and page.get_by_role("button", name=re.compile(r"Create webhook|Cancel|Send test", re.I)).count() > 0
            and bool(re.search(r"Endpoint URL", dlg.inner_text() if dlg.count() else "", re.I))
        )
        page.keyboard.press("Escape")
        err = [x for x in CONSOLE if x.startswith("error:")]
        stab_ok = len(err) < 8
        p = shot(page, "C7")
        c7_ok = perf_ok and empty_help and a11y_ok and stab_ok
        add(
            "C7-QUALITY",
            "Perf + usability + a11y + console stability",
            "PASS" if c7_ok else "FAIL",
            p,
            "Pages/APIs within soft budgets; empty-state help; dialog a11y; no error storm.",
            "Timed nav/API; empty Webhooks; New Webhook dialog; console errors.",
            f"perf={perf_ok} ({t_wh:.1f}s/{t_test:.1f}s/{create_ms:.0f}ms/{test_ms:.0f}ms) empty={empty_help} a11y={a11y_ok} errors={len(err)}",
            "PASS — quality pack OK." if c7_ok else "FAIL — one or more quality checks failed.",
            "NON-FUNCTIONAL",
            "Quality",
        )

        # ---------- C8 Access gaps ----------
        add(
            "C8-ACCESS",
            "Member role + never-connected call.failed",
            "BLOCKED",
            p,
            "Member access matrix + call.failed for never-connected phone calls.",
            "Ticket requires Member account and phone/never-connect path.",
            "Member account <FILL IN>; Calls/phone access <FILL IN>.",
            "BLOCKED — credentials/phone not provided on ticket.",
            "FUNCTIONAL",
            "Access",
        )

        write_report()
        print(json.dumps({r["key"]: r["status"] for r in CHECKS}, indent=2))
        print("REPORT", (DESK / "COVER_ALL_REPORT.html").resolve().as_uri())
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
