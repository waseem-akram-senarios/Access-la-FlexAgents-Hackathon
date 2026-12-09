#!/usr/bin/env python3
"""Re-capture GIFIC-223 evidence with PRECISE bounding boxes on the failing/passing UI parts.

Fixes blank screenshots and draws labeled boxes on the exact elements that prove PASS/FAIL.
"""
from __future__ import annotations

import json
import re
import textwrap
import time
from pathlib import Path

from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gific214_playwright_live import ensure_logged_in, staging_login  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
ORG = "6aa1562861347fe1a3087d63"
AGENT = "6af703a01d07b8f78656fe4f"
OUT = ROOT / "eval/reports/gific223_senior_qa"
EV, BOX = OUT / "evidence", OUT / "boxed"
DESK = Path("/home/senarios/Desktop/GIFIC223_senior_qa")
RESULTS = OUT / "results.json"
for d in (OUT, EV, BOX, DESK):
    d.mkdir(parents=True, exist_ok=True)

SUITE_SID = "6b1936371e731bb6a7b6f0aa"
AUTH = {"Content-Type": "application/json", "Accept": "application/json"}

STATUS_COLOR = {"PASS": "#16a34a", "FAIL": "#dc2626", "BLOCKED": "#2563eb"}
STATUS_BG = {"PASS": "#dcfce7", "FAIL": "#fee2e2", "BLOCKED": "#dbeafe"}
STATUS_FG = {"PASS": "#14532d", "FAIL": "#7f1d1d", "BLOCKED": "#1e3a5f"}


def body(page):
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def goto(page, path):
    page.goto(BASE + path, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=40000)
    except Exception:
        pass
    time.sleep(1.0)
    ensure_logged_in(page)
    for _ in range(40):
        if "Loading organizations" not in body(page):
            break
        time.sleep(1)


def overlay(page, t):
    try:
        page.evaluate(
            """(t)=>{let el=document.getElementById('qa-live');
 if(!el){el=document.createElement('div');el.id='qa-live';
 el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#111827;color:#fde68a;padding:10px 14px;font:700 14px Arial;border-bottom:3px solid #22d3ee';
 document.body.appendChild(el);}
 el.innerHTML='<div style="font-size:11px;opacity:.85;color:#fff">GIFIC-223 · PRECISE FAIL/PASS BOXES</div><div>'+t+'</div>';}""",
            t[:260],
        )
    except Exception:
        pass


def clear_overlay(page):
    try:
        page.evaluate("()=>{const el=document.getElementById('qa-live'); if(el) el.remove();}")
    except Exception:
        pass


def box_from_locator(page, locator, label: str, limit=3):
    """Return list of {x,y,w,h,label} in CSS pixels for matching locators."""
    out = []
    try:
        n = min(locator.count(), limit)
    except Exception:
        return out
    for i in range(n):
        try:
            loc = locator.nth(i)
            loc.scroll_into_view_if_needed(timeout=3000)
            time.sleep(0.2)
            b = loc.bounding_box()
            if b and b.get("width", 0) > 2 and b.get("height", 0) > 2:
                out.append({"x": b["x"], "y": b["y"], "w": b["width"], "h": b["height"], "label": label})
        except Exception:
            pass
    return out


def box_by_text(page, pattern, label, exact=False):
    loc = page.get_by_text(pattern, exact=exact)
    return box_from_locator(page, loc, label)


def box_by_role(page, role, name, label):
    loc = page.get_by_role(role, name=re.compile(name, re.I))
    return box_from_locator(page, loc, label)


def shot_raw(page, name: str) -> Path:
    clear_overlay(page)
    time.sleep(0.3)
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), type="png", full_page=False)
    return p


def draw_precise(src: Path, status: str, tid: str, feature: str, sid: str, boxes: list, note: str, expected: str, actual: str, why: str) -> Path:
    color = STATUS_COLOR[status]
    bg = STATUS_BG[status]
    fg = STATUS_FG[status]
    img = Image.open(src).convert("RGB")
    W, H = img.size
    # Playwright screenshot with device_scale_factor=2 → boxes are CSS px; scale to image px
    # Detect scale: viewport was 1600x1000, image often 3200x2000
    scale_x = W / 1600.0
    scale_y = H / 1000.0

    annotated = img.copy()
    dr = ImageDraw.Draw(annotated)
    try:
        font_l = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", max(18, int(16 * scale_x)))
        font_s = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", max(14, int(13 * scale_x)))
        font_body = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", max(14, int(13 * scale_x)))
        font_title = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", max(22, int(20 * scale_x)))
        font_badge = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", max(26, int(24 * scale_x)))
    except Exception:
        font_l = font_s = font_body = font_title = font_badge = ImageFont.load_default()

    # Top strip on screenshot
    strip = int(48 * scale_y)
    dr.rectangle([0, 0, W, strip], fill=color)
    dr.text((12, 10), f"{status} | {tid} | Session ID: {sid}", fill="white", font=font_l)

    if not boxes:
        # fallback: center callout
        boxes = [{"x": 80, "y": 120, "w": 1440, "h": 700, "label": f"{status}: see note — exact control not found"}]

    for i, b in enumerate(boxes):
        x = int(b["x"] * scale_x)
        y = int(b["y"] * scale_y)
        w = int(b["w"] * scale_x)
        h = int(b["h"] * scale_y)
        # clamp
        x = max(0, min(x, W - 4))
        y = max(strip + 4, min(y, H - 4))
        w = max(20, min(w, W - x - 2))
        h = max(16, min(h, H - y - 2))
        thick = max(4, int(5 * scale_x))
        for t in range(thick):
            dr.rectangle([x - t, y - t, x + w + t, y + h + t], outline=color)
        # label pill above box
        label = b.get("label") or status
        tb = dr.textbbox((0, 0), label, font=font_s)
        lw, lh = tb[2] - tb[0] + 16, tb[3] - tb[1] + 10
        ly = max(strip + 2, y - lh - 6)
        lx = min(x, W - lw - 4)
        dr.rectangle([lx, ly, lx + lw, ly + lh], fill=color)
        dr.text((lx + 8, ly + 4), label, fill="white", font=font_s)
        # number marker
        dr.ellipse([x - 18, y - 18, x + 6, y + 6], fill=color)
        dr.text((x - 12, y - 16), str(i + 1), fill="white", font=font_s)

    # Explanation panel above
    scale = 2 if W >= 1800 else 1
    panel = Image.new("RGB", (W, 900 * scale), bg)
    pdr = ImageDraw.Draw(panel)
    pad = 18 * scale
    y = 16 * scale
    max_w = W - 2 * pad

    def wrap(text, font, fill, gap=4):
        nonlocal y
        avg = max(7, font.size // 2)
        for line in textwrap.wrap(str(text), max(36, max_w // avg)) or [""]:
            pdr.text((pad, y), line, fill=fill, font=font)
            y = pdr.textbbox((pad, y), line, font=font)[3] + gap

    pdr.rectangle([0, 0, W, 64 * scale], fill=color)
    pdr.text((pad, 16 * scale), f"{status}  ·  GIFIC-223  ·  {tid}", fill="white", font=font_title)
    y = 76 * scale
    wrap(feature, font_l, "#0f172a", 8)
    # SID box
    sid_line = f"SESSION ID: {sid}"
    tb = pdr.textbbox((pad, y), sid_line, font=font_l)
    pdr.rectangle([pad - 4, y - 4, W - pad + 4, tb[3] + 10], fill="#fde68a", outline="#ca8a04", width=3)
    pdr.text((pad, y), sid_line, fill="#0f172a", font=font_l)
    y = tb[3] + 16 * scale
    wrap("NUMBERED BOXES on screenshot = exact UI part that PASS/FAIL refers to", font_s, color, 6)
    wrap("WHERE IT FAILED / PASSED", font_l, fg, 4)
    wrap(note, font_body, "#0f172a", 6)
    wrap("EXPECTED", font_l, fg, 4)
    wrap(expected, font_body, "#0f172a", 6)
    wrap("ACTUAL", font_l, fg, 4)
    wrap(actual, font_body, "#0f172a", 6)
    wrap(f"WHY {status}", font_l, fg, 4)
    wrap(why, font_body, "#0f172a", 6)
    panel_h = min(y + 12 * scale, 1100 * scale)

    out = Image.new("RGB", (W, int(panel_h) + H), (255, 255, 255))
    out.paste(panel.crop((0, 0, W, int(panel_h))), (0, 0))
    out.paste(annotated, (0, int(panel_h)))
    # badge
    d3 = ImageDraw.Draw(out)
    d3.rectangle([14, 14, 14 + 200 * scale, 14 + 56 * scale], fill=color)
    d3.text((28, 24), status, fill="white", font=font_badge)

    for old in DESK.glob(f"*_{tid}.png"):
        try:
            old.unlink()
        except Exception:
            pass
    dest = DESK / f"{status}_{tid}.png"
    out.save(BOX / f"{status}_{tid}.png")
    out.save(dest)
    return dest


def capture_cases(page, ctx):
    data = json.loads(RESULTS.read_text())
    cases = data["cases"]
    sid = SUITE_SID
    results_meta = {}

    # ---------- QA-F7-07 PASS first (smoke) ----------
    overlay(page, "Capture PASS QA-F7-07 — box events + webhook list")
    goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
    boxes = []
    boxes += box_by_role(page, "button", r"New Webhook|Create your first webhook", "PASS: New Webhook control")
    try:
        page.get_by_role("button", name=re.compile(r"New Webhook|Create your first webhook", re.I)).first.click(timeout=6000)
        time.sleep(1.2)
        boxes += box_by_text(page, "call.ended", "PASS: call.ended event present")
        boxes += box_by_text(page, "call.analyzed", "PASS: call.analyzed present")
        boxes += box_by_text(page, "call.failed", "PASS: call.failed present")
        dlg = page.locator("[role=dialog]")
        boxes += box_from_locator(page, dlg, "PASS: Webhook dialog / events area", 1)
    except Exception:
        pass
    raw = shot_raw(page, "QA-F7-07")
    page.keyboard.press("Escape")
    c = cases["QA-F7-07"]
    dest = draw_precise(
        raw, "PASS", "QA-F7-07", c["feature"], sid, boxes,
        "Green boxes mark the Webhook dialog events that exist (call.ended / analyzed / failed).",
        c["expected"], c["actual"], c.get("why") or "PASS",
    )
    c["session_id"] = sid
    c["evidence"] = str(dest)
    c["image_link"] = dest.as_uri()
    results_meta["QA-F7-07"] = boxes

    # ---------- QA-F7-08 PASS invalid URL ----------
    overlay(page, "Capture PASS QA-F7-08 — invalid URL field")
    goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
    page.get_by_role("button", name=re.compile(r"New Webhook|Create your first webhook", re.I)).first.click(timeout=8000)
    time.sleep(1)
    loc = page.locator("#webhook-url").first
    loc.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.type("not-a-url", delay=15)
    try:
        page.locator("[role=dialog] button:has-text('Create webhook')").click(timeout=4000)
        time.sleep(1)
    except Exception:
        pass
    boxes = box_from_locator(page, page.locator("#webhook-url"), "PASS: invalid URL kept in field")
    boxes += box_from_locator(page, page.locator("[role=dialog]"), "PASS: dialog still open (rejected)", 1)
    boxes += box_by_role(page, "button", r"Create webhook", "PASS: Create still available / not saved")
    raw = shot_raw(page, "QA-F7-08")
    page.keyboard.press("Escape")
    c = cases["QA-F7-08"]
    dest = draw_precise(
        raw, "PASS", "QA-F7-08", c["feature"], sid, boxes,
        "Green boxes mark the invalid URL field and dialog that stayed open instead of saving.",
        c["expected"], c["actual"], c.get("why") or "PASS",
    )
    c["session_id"] = sid
    c["evidence"] = str(dest)
    c["image_link"] = dest.as_uri()

    # ---------- QA-F7-02 FAIL HMAC ----------
    overlay(page, "Capture FAIL QA-F7-02 — HMAC missing on form")
    goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
    page.get_by_role("button", name=re.compile(r"New Webhook|Create your first webhook", re.I)).first.click(timeout=8000)
    time.sleep(1.2)
    boxes = box_from_locator(page, page.locator("[role=dialog]"), "FAIL: dialog has NO HMAC/signing key UI", 1)
    boxes += box_from_locator(page, page.locator("#webhook-url"), "FAIL: only URL — no signature secret field nearby")
    boxes += box_by_text(page, "Custom headers", "FAIL: headers exist but not HMAC signing")
    # If HMAC text absent, still box events area
    boxes += box_by_text(page, "Events", "FAIL: Events section present; signing section absent")
    raw = shot_raw(page, "QA-F7-02")
    page.keyboard.press("Escape")
    c = cases["QA-F7-02"]
    dest = draw_precise(
        raw, "FAIL", "QA-F7-02", c["feature"], sid, boxes,
        "Red boxes mark the New Webhook form where HMAC / signing-key controls are MISSING (only URL, events, headers).",
        c["expected"], c["actual"], c.get("why") or "FAIL",
    )
    c["session_id"] = sid
    c["evidence"] = str(dest)
    c["image_link"] = dest.as_uri()

    # ---------- QA-F7-03 FAIL Text type ----------
    overlay(page, "Capture FAIL QA-F7-03 — Text type missing")
    goto(page, f"/organization/{ORG}/agent/{AGENT}/post-call-tags")
    for _ in range(3):
        page.evaluate(
            """()=>{const b=[...document.querySelectorAll('button')].filter(x=>/New tag/i.test(x.innerText||'')); if(b.length) b[b.length-1].click();}"""
        )
        time.sleep(1.2)
        if page.locator("[role=dialog]").count():
            break
    boxes = box_from_locator(page, page.locator("[role=dialog]"), "FAIL: New tag dialog — Text type NOT listed", 1)
    for label, name in (("FAIL: only Yes/No (no Text)", "Yes / No"), ("FAIL: Choice present (legacy)", "Choice"), ("FAIL: Score present (legacy)", "Score")):
        boxes += box_by_text(page, name, label)
    # Answer type section
    boxes += box_by_text(page, "Answer type", "FAIL: Answer type — Text/Number/Date missing here")
    raw = shot_raw(page, "QA-F7-03")
    page.keyboard.press("Escape")
    c = cases["QA-F7-03"]
    dest = draw_precise(
        raw, "FAIL", "QA-F7-03", c["feature"], sid, boxes,
        "Red boxes mark Answer type options. Only legacy Yes/No · Choice · Score — Text is missing.",
        c["expected"], c["actual"], c.get("why") or "FAIL",
    )
    c["session_id"] = sid
    c["evidence"] = str(dest)
    c["image_link"] = dest.as_uri()

    # ---------- QA-F7-05 FAIL Number/Date ----------
    overlay(page, "Capture FAIL QA-F7-05 — Number/Date missing")
    goto(page, f"/organization/{ORG}/agent/{AGENT}/post-call-tags")
    for _ in range(3):
        page.evaluate(
            """()=>{const b=[...document.querySelectorAll('button')].filter(x=>/New tag/i.test(x.innerText||'')); if(b.length) b[b.length-1].click();}"""
        )
        time.sleep(1.2)
        if page.locator("[role=dialog]").count():
            break
    boxes = box_from_locator(page, page.locator("[role=dialog]"), "FAIL: Number and Date types MISSING in dialog", 1)
    boxes += box_by_text(page, "Answer type", "FAIL: Answer type control — no Number/Date")
    boxes += box_by_text(page, "Yes / No", "FAIL: legacy Yes/No only")
    boxes += box_by_text(page, "Choice", "FAIL: legacy Choice only")
    boxes += box_by_text(page, "Score", "FAIL: legacy Score only")
    raw = shot_raw(page, "QA-F7-05")
    page.keyboard.press("Escape")
    c = cases["QA-F7-05"]
    dest = draw_precise(
        raw, "FAIL", "QA-F7-05", c["feature"], sid, boxes,
        "Red boxes mark Answer type. Number and Date are not offered — only legacy types.",
        c["expected"], c["actual"], c.get("why") or "FAIL",
    )
    c["session_id"] = sid
    c["evidence"] = str(dest)
    c["image_link"] = dest.as_uri()

    # ---------- QA-F7-04 FAIL retry/resend ----------
    overlay(page, "Capture FAIL QA-F7-04 — no Resend/Failed")
    goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
    boxes = []
    # Whole webhooks main panel
    main = page.locator("main, [class*='content'], body").first
    boxes += box_from_locator(page, page.get_by_text("Webhooks", exact=False).first, "FAIL: Webhooks page — no Failed/Resend UI")
    # Search for Resend absense: box empty state or list
    if page.get_by_text(re.compile(r"No webhooks|Create your first webhook|Register an HTTP", re.I)).count():
        boxes += box_by_text(page, re.compile(r"No webhooks|Create your first webhook|Register an HTTP", re.I), "FAIL: empty list — no delivery Failed/Resend controls")
    else:
        boxes += box_from_locator(page, page.locator("main"), "FAIL: webhook list — Resend/Failed not shown", 1)
    # Explicitly note missing
    boxes += box_by_role(page, "button", r"New Webhook|Create your first", "FAIL: only New Webhook — Resend button absent")
    raw = shot_raw(page, "QA-F7-04")
    c = cases["QA-F7-04"]
    dest = draw_precise(
        raw, "FAIL", "QA-F7-04", c["feature"], sid, boxes,
        "Red boxes mark the Webhooks UI. Failed state and Resend button are NOT present after 500 delivery attempt.",
        c["expected"], c["actual"], c.get("why") or "FAIL",
    )
    c["session_id"] = sid
    c["evidence"] = str(dest)
    c["image_link"] = dest.as_uri()

    # ---------- QA-F7-09 FAIL Export + SID search ----------
    overlay(page, "Capture FAIL QA-F7-09 — SID search empty + Export missing")
    goto(page, f"/organization/{ORG}/agent/{AGENT}/history")
    boxes = []
    search = page.locator('input[placeholder*="Search" i], input[aria-label*="Search" i]')
    if search.count():
        search.first.fill(sid)
        search.first.press("Enter")
        time.sleep(2.5)
        boxes += box_from_locator(page, search.first, "FAIL: searched this Session ID here")
    if page.get_by_text(re.compile(r"No conversations match", re.I)).count():
        boxes += box_by_text(page, re.compile(r"No conversations match", re.I), "FAIL: SID search returned NO match")
    else:
        boxes += box_from_locator(page, page.locator("main"), "FAIL: History results for SID", 1)
    raw = shot_raw(page, "QA-F7-09")
    # also try open a conversation for Export
    goto(page, f"/organization/{ORG}/agent/{AGENT}/history")
    time.sleep(1)
    try:
        page.get_by_text("Web call", exact=False).first.click(timeout=6000)
        time.sleep(2)
        boxes2 = []
        if not re.search(r"Export conversation", body(page), re.I):
            boxes2 += box_from_locator(page, page.locator("main"), "FAIL: conversation detail — Export conversation MISSING", 1)
            boxes2 += box_by_text(page, "Tags", "Detail opened — Export not in this chrome")
        raw2 = shot_raw(page, "QA-F7-09b")
        # merge: prefer detail shot with export missing as primary if we got boxes2
        if boxes2:
            raw = raw2
            boxes = boxes2 + boxes[:1]
    except Exception:
        pass
    c = cases["QA-F7-09"]
    dest = draw_precise(
        raw, "FAIL", "QA-F7-09", c["feature"], sid, boxes,
        "Red boxes mark Session ID search empty result and/or conversation detail where Export is missing.",
        c["expected"], c["actual"], c.get("why") or "FAIL",
    )
    c["session_id"] = sid
    c["evidence"] = str(dest)
    c["image_link"] = dest.as_uri()

    # ---------- QA-F7-01 FAIL live delivery ----------
    overlay(page, "Capture FAIL QA-F7-01 — live delivery miss")
    # Show History with SID context + webhooks
    goto(page, f"/organization/{ORG}/agent/{AGENT}/history")
    boxes = []
    try:
        page.get_by_text("Web call", exact=False).first.click(timeout=6000)
        time.sleep(2)
        # box call id if visible
        boxes += box_by_text(page, re.compile(r"Call\s+[0-9a-f]{10,}", re.I), "FAIL: call finished — but webhook live events = 0")
        boxes += box_from_locator(page, page.locator("main"), "FAIL: conversation exists; receiver got no call.ended/analyzed", 1)
    except Exception:
        boxes += box_from_locator(page, page.locator("main"), "FAIL: History — live webhook delivery missing for SID", 1)
    # annotate with SID search strip
    search = page.locator('input[placeholder*="Search" i]')
    if search.count() == 0:
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        boxes = box_by_text(page, "Webhooks", "FAIL: Agent Webhooks configured path")
        boxes += box_from_locator(page, page.locator("main"), f"FAIL: after hang-up SID {sid} — 0 live POSTs to receiver", 1)
    raw = shot_raw(page, "QA-F7-01")
    c = cases["QA-F7-01"]
    dest = draw_precise(
        raw, "FAIL", "QA-F7-01", c["feature"], sid, boxes,
        f"Red boxes mark the finished call / History UI for Session ID {sid}. Receiver log had ZERO live call.ended/call.analyzed (delivery AC fail).",
        c["expected"], c["actual"], c.get("why") or "FAIL",
    )
    c["session_id"] = sid
    c["evidence"] = str(dest)
    c["image_link"] = dest.as_uri()

    # ---------- QA-F7-10 PASS stability ----------
    overlay(page, "Capture PASS QA-F7-10")
    goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
    boxes = box_by_text(page, "Webhooks", "PASS: Webhooks screen loaded (no console storm)")
    boxes += box_by_role(page, "button", r"New Webhook|Create your first", "PASS: primary action available")
    raw = shot_raw(page, "QA-F7-10")
    c = cases["QA-F7-10"]
    dest = draw_precise(
        raw, "PASS", "QA-F7-10", c["feature"], sid, boxes,
        "Green boxes mark stable Webhooks UI used during console probe.",
        c["expected"], c["actual"], c.get("why") or "PASS",
    )
    c["session_id"] = sid
    c["evidence"] = str(dest)
    c["image_link"] = dest.as_uri()

    # ---------- BLOCKED 06/11/12 ----------
    for tid, title_bit in (
        ("QA-F7-06", "FAIL path BLOCKED: need test phone for call.failed"),
        ("QA-F7-11", "BLOCKED: Member account not provided on ticket"),
        ("QA-F7-12", "BLOCKED: Second org account not provided on ticket"),
    ):
        overlay(page, f"Capture {tid}")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        boxes = box_by_text(page, "Webhooks", title_bit)
        boxes += box_from_locator(page, page.locator("main"), title_bit, 1)
        raw = shot_raw(page, tid)
        c = cases[tid]
        dest = draw_precise(
            raw, "BLOCKED", tid, c["feature"], sid, boxes,
            "Blue boxes mark the area we could reach; required access (phone/Member/2nd org) is missing so AC cannot be executed.",
            c["expected"], c["actual"], c.get("why") or "BLOCKED",
        )
        c["session_id"] = sid
        c["evidence"] = str(dest)
        c["image_link"] = dest.as_uri()

    data["suite_session_id"] = sid
    if sid not in data.get("session_ids", []):
        data.setdefault("session_ids", []).append(sid)
    RESULTS.write_text(json.dumps(data, indent=2))
    write_html(data)
    print("DONE precise boxes")


def write_html(data):
    cases = [data["cases"][f"QA-F7-{i:02d}"] for i in range(1, 13)]
    counts = {s: sum(1 for c in cases if c["status"] == s) for s in ("PASS", "FAIL", "BLOCKED")}
    parts = [
        "<!DOCTYPE html><html><head><meta charset=utf-8><title>Precise FAIL/PASS boxes + Session ID</title>",
        "<style>body{margin:0;background:#f8fafc;font-family:system-ui}.wrap{max-width:1200px;margin:0 auto;padding:24px}",
        ".hero{background:#0f172a;color:#fff;padding:22px;border-radius:14px}table{width:100%;border-collapse:collapse;background:#fff;margin:14px 0}",
        "th,td{padding:9px;border-bottom:1px solid #e2e8f0;font-size:13px;text-align:left;vertical-align:top}th{background:#e2e8f0}",
        ".pass{color:#16a34a;font-weight:800}.fail{color:#dc2626;font-weight:800}.blocked{color:#2563eb;font-weight:800}",
        "article{margin:20px 0;background:#fff;border-radius:12px;overflow:hidden}header{padding:12px 14px;display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}",
        ".sid{background:#fde68a;padding:8px 12px;border-radius:8px;font-weight:800;display:inline-block}",
        "img{max-width:100%;display:block}a.code{word-break:break-all;background:#334155;color:#e2e8f0;padding:2px 8px;border-radius:6px}</style></head><body><div class=wrap>",
        "<div class=hero><h1 style='margin:0 0 8px'>Precise bounding boxes — where each case passes/fails</h1>",
        f"<p>Session ID on every case: <code>{data.get('suite_session_id')}</code><br>",
        "Numbered colored boxes mark the <b>exact UI part</b>. Red=FAIL · Green=PASS · Blue=BLOCKED</p>",
        f"<p>PASS {counts['PASS']} · FAIL {counts['FAIL']} · BLOCKED {counts['BLOCKED']}</p></div>",
        "<table><tr><th>ID</th><th>Status</th><th>Session ID</th><th>Image</th></tr>",
    ]
    for c in cases:
        cls = {"PASS": "pass", "FAIL": "fail", "BLOCKED": "blocked"}[c["status"]]
        parts.append(
            f"<tr><td>{c['test_case_id']}</td><td class={cls}>{c['status']}</td>"
            f"<td><code>{c['session_id']}</code></td>"
            f"<td><a href='{c['image_link']}'>{Path(c['evidence']).name}</a></td></tr>"
        )
    parts.append("</table>")
    for c in cases:
        border = STATUS_COLOR[c["status"]]
        bg = STATUS_BG[c["status"]]
        fg = STATUS_FG[c["status"]]
        parts.append(
            f"<article style='border:4px solid {border}'><header style='background:{bg};color:{fg}'>"
            f"<div><b>{c['test_case_id']}</b> — {c['feature']}</div>"
            f"<div style='background:{border};color:#fff;padding:8px 14px;border-radius:999px;font-weight:800'>{c['status']}</div>"
            f"</header><div style='padding:14px'><div class=sid>SESSION ID: {c['session_id']}</div>"
            f"<p><b>Expected:</b> {c.get('expected')}<br><b>Actual:</b> {c.get('actual')}<br><b>Why:</b> {c.get('why')}</p>"
            f"<p><a class=code href='{c['image_link']}'>{c['image_link']}</a></p></div>"
            f"<img src='{Path(c['evidence']).name}'/></article>"
        )
    parts.append("</div></body></html>")
    html = "\n".join(parts)
    (DESK / "PRECISE_BOXES_REPORT.html").write_text(html)
    (OUT / "PRECISE_BOXES_REPORT.html").write_text(html)
    (DESK / "BOUNDING_BOX_REPORT.html").write_text(html)
    (DESK / "SENIOR_QA_REPORT.html").write_text(html)


def main():
    global AUTH
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False, slow_mo=80, args=["--no-sandbox", "--disable-http2", "--force-device-scale-factor=2"]
        )
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=2)
        page = ctx.new_page()

        def on_req(req):
            if "api-staging.flexagents.ai" in req.url and "authorization" in req.headers:
                AUTH["Authorization"] = req.headers["authorization"]

        page.on("request", on_req)
        for i in range(5):
            try:
                staging_login(page)
                break
            except Exception:
                time.sleep(2)
        capture_cases(page, ctx)
        print("REPORT", (DESK / "PRECISE_BOXES_REPORT.html").resolve().as_uri())
        ctx.close()
        browser.close()


if __name__ == "__main__":
    main()
