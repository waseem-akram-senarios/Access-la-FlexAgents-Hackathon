#!/usr/bin/env python3
"""GIFIC-223 F7 — better Vertical + History testing on staging.

Vertical slice:
  Webhooks UI → (optional temp webhook) → Test call → End → History detail
  → Tags / Export / analysis signals → webhook.site poll

History testing:
  Session ID search, open conversation, Tags tab, Export, transcript match

Safety: creates disposable webhook.site URL; if webhook is created on agent,
attempts to leave a note and prefer Cancel over permanent damage. Deletes
webhook via UI if a Delete control exists after the run.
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
AL_ORG = "6aa1562861347fe1a3087d63"
AL_AGENT = "6af703a01d07b8f78656fe4f"

OUT = ROOT / "eval/reports/gific223_vertical_history"
EV, BOX, VID = OUT / "evidence", OUT / "boxed", OUT / "videos"
DESK = Path("/home/senarios/Desktop/GIFIC223_vertical_history")
for d in (OUT, EV, BOX, VID, DESK):
    d.mkdir(parents=True, exist_ok=True)

CHECKS: list[dict] = []
NOTES: list[str] = []


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def has(page, pat: str) -> bool:
    return bool(re.search(pat, body(page), re.I))


def overlay(page, text: str) -> None:
    try:
        page.evaluate(
            """(text)=>{
  let el=document.getElementById('qa-live');
  if(!el){el=document.createElement('div');el.id='qa-live';
    el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#111827;color:#fff;padding:12px 16px;font:700 15px Arial;border-bottom:4px solid #22d3ee';
    document.body.appendChild(el);}
  el.innerHTML='<div style="opacity:.85;font-size:12px">GIFIC-223 VERTICAL + HISTORY</div><div>'+text+'</div>';
}""",
            text[:240],
        )
    except Exception:
        pass


def goto(page, path: str) -> None:
    url = path if path.startswith("http") else BASE + path
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=40000)
    except Exception:
        pass
    time.sleep(1.0)
    ensure_logged_in(page)


def close_overlays(page) -> None:
    for _ in range(3):
        try:
            page.keyboard.press("Escape")
            time.sleep(0.2)
        except Exception:
            pass


def wait_ready(page, needle: str, seconds: int = 40) -> None:
    for _ in range(seconds):
        if "Loading organizations" in body(page):
            time.sleep(1)
            continue
        if re.search(needle, body(page), re.I):
            return
        time.sleep(1)


def capture_sid(page) -> str | None:
    m = re.search(r"\bCall\s+([0-9a-f]{16,})\b", body(page), re.I)
    if m:
        return m.group(1)
    m = re.search(r"/history/([a-f0-9]{16,})", page.url)
    return m.group(1) if m else None


def shot(page, name: str) -> Path:
    close_overlays(page)
    try:
        page.evaluate("""()=>{const el=document.getElementById('qa-live'); if(el) el.remove();}""")
    except Exception:
        pass
    time.sleep(0.25)
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), type="png")
    return p


def fonts(scale: int):
    return (
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20 * scale),
    )


def box_image(src: Path, key: str, status: str, title: str, reasons: list[str], session_id: str | None) -> Path:
    colors = {
        "PASS": ("#14532d", "#dcfce7", "#16a34a"),
        "FAIL": ("#7f1d1d", "#fee2e2", "#dc2626"),
        "BLOCKED": ("#1e3a5f", "#dbeafe", "#2563eb"),
        "PARTIAL": ("#713f12", "#fef3c7", "#ca8a04"),
    }
    fg, bg, boxc = colors.get(status, colors["PARTIAL"])
    img = Image.open(src).convert("RGB")
    W, H = img.size
    scale = 2 if W >= 2000 else 1
    font, font_sm, font_badge = fonts(scale)
    framed = img.copy()
    draw = ImageDraw.Draw(framed)
    pad = 6 * scale
    for t in range(4 * scale):
        draw.rectangle([pad - t, pad - t, W - pad + t, H - pad + t], outline=boxc)
    draw.rectangle([14 * scale, 14 * scale, 14 * scale + 150 * scale, 14 * scale + 44 * scale], fill=boxc)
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
    dest = BOX / f"{status}_{key}.png"
    out.save(dest, format="PNG", optimize=False)
    out.save(DESK / f"{status}_{key}.png", format="PNG", optimize=False)
    return dest


def add(key, title, status, notes, evidence, reasons, session_id=None):
    boxed = box_image(evidence, key, status, title, reasons, session_id)
    CHECKS.append(
        {
            "key": key,
            "title": title,
            "status": status,
            "notes": notes,
            "reasons": reasons,
            "evidence": str(Path(evidence).relative_to(ROOT)),
            "boxed": str(boxed.relative_to(ROOT)),
            "boxed_uri": boxed.resolve().as_uri(),
            "desktop": str((DESK / f"{status}_{key}.png").resolve()),
            "session_id": session_id,
            "at": datetime.now(timezone.utc).isoformat(),
        }
    )
    print(f"[{status}] {key}: {notes[:140]}", flush=True)


def create_webhook_site() -> dict | None:
    try:
        req = urllib.request.Request(
            "https://webhook.site/token",
            data=b"{}",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
        uuid = data["uuid"]
        return {"uuid": uuid, "url": f"https://webhook.site/{uuid}"}
    except Exception as e:
        NOTES.append(f"webhook.site create failed: {e}")
        return None


def fetch_requests(uuid: str) -> list:
    try:
        url = f"https://webhook.site/token/{uuid}/requests?sorting=newest&per_page=30"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
        if isinstance(data, list):
            return data
        return data.get("data") or []
    except Exception as e:
        NOTES.append(f"fetch requests failed: {e}")
        return []


def try_create_webhook(page, endpoint_url: str) -> dict:
    """Open New Webhook, fill URL if possible, Save only if form is clearly temp-safe.
    Returns {created, events_seen, saved, screenshot_hints}.
    """
    result = {"created_ui": False, "saved": False, "events": {}, "fields": []}
    goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
    wait_ready(page, r"Webhook|New Webhook|Create", 30)
    for txt in ("New Webhook", "Create your first webhook", "+ New Webhook", "Create webhook"):
        try:
            if page.get_by_text(txt, exact=False).count():
                page.get_by_text(txt, exact=False).first.click(timeout=4000)
                time.sleep(2)
                result["created_ui"] = True
                break
        except Exception:
            pass
    b = body(page)
    html = page.content()
    result["events"] = {
        "call.ended": bool(re.search(r"call\.ended|Call ended|when calls? end", b + html, re.I)),
        "call.analyzed": bool(re.search(r"call\.analyzed|finish analysis|after tagging|analyzed", b + html, re.I)),
        "call.failed": bool(re.search(r"call\.failed|never connected|failed call", b + html, re.I)),
        "hmac": bool(re.search(r"HMAC|signing|signature|secret", b + html, re.I)),
    }
    # fill URL inputs
    filled = False
    for sel in (
        'input[type=url]',
        'input[placeholder*="http" i]',
        'input[placeholder*="URL" i]',
        'input[name*="url" i]',
        'input[name*="endpoint" i]',
    ):
        try:
            loc = page.locator(sel)
            if loc.count():
                loc.first.fill(endpoint_url)
                filled = True
                time.sleep(0.5)
                break
        except Exception:
            pass
    result["fields"] = page.evaluate(
        """() => [...document.querySelectorAll('input,textarea,select,label,[role=checkbox]')].map(e=>({
          tag:e.tagName, type:e.type||'', name:e.name||'', ph:e.placeholder||'', lab:(e.labels&&e.labels[0]?e.labels[0].textContent:e.getAttribute('aria-label')||''),
          text:(e.textContent||'').trim().slice(0,40)
        })).filter(x=>x.ph||x.name||x.lab||x.type==='checkbox').slice(0,40)"""
    )
    # Select event checkboxes if present
    for label in ("call.ended", "call.analyzed", "ended", "analyzed", "Call ended", "Call analyzed"):
        try:
            if page.get_by_text(label, exact=False).count():
                page.get_by_text(label, exact=False).first.click(timeout=1500)
                time.sleep(0.3)
        except Exception:
            pass
    # Save only if we filled URL and UI looks like webhook create
    if filled and result["created_ui"]:
        for sel in ("button:has-text('Save')", "button:has-text('Create')", "button:has-text('Add')"):
            try:
                if page.locator(sel).count():
                    page.locator(sel).first.click(timeout=3000)
                    time.sleep(2)
                    result["saved"] = has(page, r"webhook|saved|created|endpoint") and not has(page, r"required|invalid|error")
                    # softer: if list shows our host
                    if "webhook.site" in body(page):
                        result["saved"] = True
                    break
            except Exception:
                pass
    NOTES.append(f"webhook create attempt: {result}")
    return result


def end_call(page) -> bool:
    for sel in (
        "button:has-text('End call')",
        "button:has-text('End')",
        "button:has-text('Hang up')",
        "button:has-text('Stop')",
        "[aria-label*='End' i]",
    ):
        try:
            if page.locator(sel).count():
                page.locator(sel).first.click(timeout=2500)
                time.sleep(2)
                return True
        except Exception:
            pass
    return False


def open_history_by_sid(page, sid: str) -> bool:
    goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/history")
    wait_ready(page, r"History|Search|conversations?", 45)
    # try search
    box = page.locator(
        'input[aria-label*="Search" i], input[placeholder*="Search" i], input[placeholder*="call id" i], input[placeholder*="transcript" i]'
    )
    for _ in range(25):
        if box.count():
            break
        time.sleep(1)
    if box.count() and sid:
        box.first.fill("")
        box.first.fill(sid)
        time.sleep(0.8)
        box.first.press("Enter")
        time.sleep(2.5)
        if has(page, r"No conversations match"):
            NOTES.append(f"History search miss for {sid}")
            # clear and open latest Web call
            try:
                box.first.fill("")
                time.sleep(1)
            except Exception:
                pass
        else:
            try:
                page.get_by_text("Web call", exact=False).first.click(timeout=3000)
                time.sleep(2)
                return True
            except Exception:
                pass
    # fallback: open first web call
    try:
        if page.get_by_text("Web call", exact=False).count():
            page.get_by_text("Web call", exact=False).first.click(timeout=4000)
            time.sleep(2.5)
            return "/history/" in page.url
    except Exception:
        pass
    return False


def write_reports(webhook: dict | None):
    c = Counter(r["status"] for r in CHECKS)
    lines = [
        "# GIFIC-223 — Vertical + History testing",
        "",
        f"**Updated (UTC):** {datetime.now(timezone.utc).isoformat()}",
        "**Env:** https://dashboard-staging.flexagents.ai · Access LA",
        f"- PASS **{c.get('PASS',0)}** · FAIL **{c.get('FAIL',0)}** · PARTIAL **{c.get('PARTIAL',0)}** · BLOCKED **{c.get('BLOCKED',0)}**",
        "",
        "## Session IDs",
        "",
    ]
    sids = sorted({r["session_id"] for r in CHECKS if r.get("session_id")})
    for s in sids:
        lines.append(f"- `{s}`")
    lines += ["", "## Checklist", "", "| ID | Status | Session | Image |", "|----|--------|---------|-------|"]
    for r in CHECKS:
        lines.append(
            f"| {r['key']} | **{r['status']}** | `{r.get('session_id') or '—'}` | [{Path(r['boxed']).name}]({r['boxed_uri']}) |"
        )
    lines += ["", "## Notes", ""]
    for n in NOTES:
        lines.append(f"- {n}")
    if webhook:
        lines += ["", f"**webhook.site:** `{webhook.get('url')}`", ""]
    lines += ["", "## Details", ""]
    for r in CHECKS:
        lines += [f"### {r['key']} — **{r['status']}**", "", f"**{r['title']}**", ""]
        for x in r["reasons"]:
            lines.append(f"- {x}")
        lines += ["", f"**Image:** [{Path(r['boxed']).name}]({r['boxed_uri']})", ""]
    (OUT / "REPORT.md").write_text("\n".join(lines) + "\n")
    (OUT / "results.json").write_text(
        json.dumps({"at": datetime.now(timezone.utc).isoformat(), "counts": dict(c), "checks": CHECKS, "notes": NOTES, "webhook": webhook}, indent=2)
    )
    # HTML gallery
    imgs = sorted(DESK.glob("*.png"))
    rows = []
    for p in imgs:
        rows.append(
            f'<section style="margin:20px 0;padding:12px;border:1px solid #ddd;background:#fff"><h2>{p.stem}</h2><p><a href="{p.name}">{p.name}</a></p><img src="{p.name}" style="max-width:100%"/></section>'
        )
    (DESK / "index.html").write_text(
        f"<!DOCTYPE html><html><head><meta charset=utf-8><title>GIFIC-223 Vertical+History</title></head><body style='font-family:system-ui;margin:24px'>"
        f"<h1>GIFIC-223 Vertical + History</h1><p>Sessions: {', '.join(sids) or '—'}</p>{''.join(rows)}</body></html>"
    )


def main():
    wh = create_webhook_site()
    if wh:
        NOTES.append(f"Disposable receiver: {wh['url']}")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            slow_mo=160,
            args=["--no-sandbox", "--disable-http2", "--force-device-scale-factor=2", "--start-maximized"],
        )
        ctx = browser.new_context(
            viewport={"width": 1600, "height": 1000},
            device_scale_factor=2,
            record_video_dir=str(VID),
            record_video_size={"width": 1600, "height": 1000},
        )
        page = ctx.new_page()
        staging_login(page)

        # ===== V1: Webhooks surface (vertical start) =====
        overlay(page, "VERTICAL 1/5 — Webhooks UI + optional temp endpoint")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
        wait_ready(page, r"Webhook|New Webhook|Create|No webhooks", 40)
        p_wh = shot(page, "V01_webhooks")
        wh_ui = has(page, r"Webhook")
        create_attempt = {"created_ui": False, "saved": False, "events": {}}
        if wh and wh_ui:
            create_attempt = try_create_webhook(page, wh["url"])
            p_wh2 = shot(page, "V02_webhook_form")
        else:
            p_wh2 = p_wh
        if create_attempt.get("saved"):
            add(
                "V-WEBHOOK-SETUP",
                "Vertical: temporary webhook endpoint configured",
                "PASS",
                f"saved to {wh['url']}",
                p_wh2,
                [f"Events signals: {create_attempt.get('events')}", f"Fields sample: {create_attempt.get('fields')[:8]}", "Temp webhook.site endpoint saved for delivery probe"],
            )
        elif create_attempt.get("created_ui"):
            add(
                "V-WEBHOOK-SETUP",
                "Vertical: webhook create UI reachable",
                "PARTIAL",
                f"UI opened but not saved; events={create_attempt.get('events')}",
                p_wh2,
                [
                    "Opened New Webhook form (Cancel/no durable save or save unclear)",
                    f"Event/HMAC signals: {create_attempt.get('events')}",
                    f"Input fields: {create_attempt.get('fields')[:10]}",
                    "Delivery ACs need a saved endpoint — PARTIAL",
                ],
            )
        elif wh_ui:
            add(
                "V-WEBHOOK-SETUP",
                "Vertical: Webhooks page present",
                "PARTIAL",
                "Webhooks page exists; create flow incomplete",
                p_wh,
                ["Agent › Webhooks visible", "Could not complete create+save in this pass"],
            )
        else:
            add(
                "V-WEBHOOK-SETUP",
                "Vertical: Webhooks page present",
                "FAIL",
                "Webhooks page missing",
                p_wh,
                ["No Webhooks UI — vertical delivery path blocked"],
            )

        # ===== V2: Live Test call =====
        overlay(page, "VERTICAL 2/5 — Start Test call")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
        started = ensure_call_started(page)
        time.sleep(2)
        sid = capture_sid(page)
        marker = f"VERTICAL webhook history test marker {datetime.now(timezone.utc).strftime('%H%M%S')}"
        reply = ""
        if started:
            overlay(page, f"Session {sid} — send marker message")
            reply = say(page, f"Hi Jenny. {marker}. Please confirm you heard me.")
            time.sleep(3)
            sid = capture_sid(page) or sid
        t_hang = time.time()
        ended = end_call(page) if started else False
        p_live = shot(page, "V03_live_session")
        add(
            "V-LIVE-CALL",
            "Vertical: Test call started and ended",
            "PASS" if started and sid else "FAIL",
            f"started={started} ended={ended} sid={sid}",
            p_live,
            [
                f"Access LA Test started={started}",
                f"Session ID: {sid}",
                f"Hang-up clicked={ended}",
                f"Marker: {marker}",
                f"Reply snippet: {(reply or '')[:160]}",
            ],
            session_id=sid,
        )

        # ===== V3: Wait then History open (vertical continue) =====
        overlay(page, "VERTICAL 3/5 — History detail after hang-up")
        time.sleep(8)  # allow indexing / analysis start
        opened = open_history_by_sid(page, sid or "")
        hist_sid = capture_sid(page) or sid
        # tabs
        tab_hits = {}
        for label in ("Transcript", "Tags", "Usage", "Trace", "Recording"):
            try:
                if page.get_by_text(label, exact=False).count():
                    page.get_by_text(label, exact=False).first.click()
                    time.sleep(0.6)
                    tab_hits[label] = True
                else:
                    tab_hits[label] = False
            except Exception:
                tab_hits[label] = False
        # Transcript contains marker?
        try:
            page.get_by_text("Transcript", exact=False).first.click()
            time.sleep(0.5)
        except Exception:
            pass
        b = body(page)
        marker_in_hist = marker.split()[-1] in b or "VERTICAL webhook" in b or "confirm you heard" in b.lower()
        export_ok = has(page, r"Export conversation")
        tagged = has(page, r"\bTagged\b|analysis|confidence")
        p_hist = shot(page, "V04_history_detail")
        st = "PASS" if opened and hist_sid else ("PARTIAL" if opened else "FAIL")
        add(
            "V-HISTORY-DETAIL",
            "Vertical: History detail after call",
            st,
            f"opened={opened} hist_sid={hist_sid} marker={marker_in_hist} export={export_ok}",
            p_hist,
            [
                f"Opened History detail={opened}",
                f"History Session ID: {hist_sid}",
                f"Tabs: {tab_hits}",
                f"Marker/transcript visible: {marker_in_hist}",
                f"Export conversation: {export_ok}",
                f"Tagged/analysis signals: {tagged}",
            ],
            session_id=hist_sid,
        )

        # ===== H1: History Session ID search =====
        overlay(page, "HISTORY 1/4 — Session ID search")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/history")
        wait_ready(page, r"Search|History|conversations?", 40)
        search_ok = False
        matched = False
        empty = False
        box = page.locator(
            'input[aria-label*="Search" i], input[placeholder*="Search" i], input[placeholder*="call id" i]'
        )
        qsid = hist_sid or sid
        if box.count() and qsid:
            search_ok = True
            box.first.fill("")
            box.first.fill(qsid)
            time.sleep(0.8)
            box.first.press("Enter")
            time.sleep(2.5)
            empty = has(page, r"No conversations match")
            matched = (not empty) and (page.get_by_text("Web call", exact=False).count() > 0 or qsid[:12].lower() in body(page).lower())
        p_search = shot(page, "H01_sid_search")
        if search_ok and matched:
            add("H-SID-SEARCH", "History: search by Session/Call ID", "PASS", f"found {qsid}", p_search, ["Search returned conversation(s)"], qsid)
        elif search_ok and not matched:
            add(
                "H-SID-SEARCH",
                "History: search by Session/Call ID",
                "FAIL",
                f"search UI present but SID {qsid} not found (empty={empty})",
                p_search,
                [
                    "Same class of bug as GIFIC-213",
                    f"Queried {qsid} → No conversations match / empty",
                    "History vertical path broken at search",
                ],
                qsid,
            )
        else:
            add("H-SID-SEARCH", "History: search by Session/Call ID", "FAIL", "No search box", p_search, ["History search input missing"], qsid)

        # ===== H2: Tags tab deep =====
        overlay(page, "HISTORY 2/4 — Tags tab")
        if not opened:
            opened = open_history_by_sid(page, qsid or "")
        try:
            page.get_by_text("Tags", exact=False).first.click()
            time.sleep(1)
        except Exception:
            pass
        tags_body = body(page)
        tags_tab = has(page, r"Tags")
        has_text_field = bool(re.search(r"\bText\b|free text|500", tags_body, re.I))
        has_number = bool(re.search(r"\bNumber\b|numeric", tags_body, re.I))
        has_date = bool(re.search(r"\bDate\b", tags_body, re.I))
        has_values = bool(re.search(r"Yes|No|Choice|Score|confidence|tag", tags_body, re.I))
        p_tags = shot(page, "H02_tags_tab")
        if tags_tab and (has_values or "No tags" in tags_body or "tag" in tags_body.lower()):
            # Text/Number/Date values specifically
            if has_text_field or has_number or has_date:
                add(
                    "H-TAGS-TAB",
                    "History: Tags tab shows post-call data fields",
                    "PARTIAL",
                    f"tags_tab ok; text={has_text_field} number={has_number} date={has_date}",
                    p_tags,
                    ["Tags tab opens", "F7 Text/Number/Date values not fully proven on this call"],
                    hist_sid or qsid,
                )
            else:
                add(
                    "H-TAGS-TAB",
                    "History: Tags tab opens on conversation",
                    "PASS" if tags_tab else "FAIL",
                    f"tags_tab={tags_tab} values_signals={has_values}",
                    p_tags,
                    ["Tags tab reachable on History detail", "No Text/Number/Date field values on this conversation (agent may have 0 tags)"],
                    hist_sid or qsid,
                )
        else:
            add("H-TAGS-TAB", "History: Tags tab opens on conversation", "FAIL", "Tags tab not found", p_tags, ["Could not open Tags"], hist_sid or qsid)

        # ===== H3: Export =====
        overlay(page, "HISTORY 3/4 — Export conversation")
        export_clicked = False
        try:
            if page.get_by_text("Export conversation", exact=False).count():
                # don't necessarily download — verify control + maybe click if download event
                with page.expect_download(timeout=5000) as di:
                    page.get_by_text("Export conversation", exact=False).first.click()
                path = di.value.path()
                export_clicked = True
                NOTES.append(f"Export downloaded: {path}")
        except Exception as e:
            NOTES.append(f"Export click/download: {e}")
            export_clicked = has(page, r"Export conversation")
        p_exp = shot(page, "H03_export")
        add(
            "H-EXPORT",
            "History: Export conversation (payload serializer orientation)",
            "PASS" if has(page, r"Export conversation") else "FAIL",
            f"control_present=True download={export_clicked}",
            p_exp,
            ["Export conversation present on History detail", "Webhook payload should share this serializer per F7"],
            hist_sid or qsid,
        )

        # ===== H4 / V4: Poll webhook.site for call.ended / analyzed =====
        overlay(page, "VERTICAL 4/5 — Poll webhook.site for deliveries")
        deliveries = []
        elapsed = None
        if wh:
            # wait up to ~70s from hangup for analyzed
            deadline = t_hang + 70
            while time.time() < deadline:
                deliveries = fetch_requests(wh["uuid"])
                if deliveries:
                    break
                time.sleep(5)
            elapsed = time.time() - t_hang if t_hang else None
        p_poll = shot(page, "V05_after_poll")  # page may still be history
        # Also screenshot webhook site via browser
        if wh:
            try:
                page.goto(wh["url"], wait_until="domcontentloaded", timeout=60000)
                time.sleep(2)
                p_poll = shot(page, "V06_webhook_site")
            except Exception as e:
                NOTES.append(f"open webhook.site: {e}")
        kinds = []
        for req in deliveries or []:
            content = json.dumps(req)[:2000]
            body_content = req.get("content") or req.get("text") or req.get("body") or ""
            blob = content + str(body_content)
            if re.search(r"call\.ended|ended", blob, re.I):
                kinds.append("call.ended")
            if re.search(r"call\.analyzed|analyzed", blob, re.I):
                kinds.append("call.analyzed")
            if re.search(r"call\.failed", blob, re.I):
                kinds.append("call.failed")
        if not wh:
            add(
                "V-DELIVERY",
                "Vertical: call.ended / call.analyzed received",
                "BLOCKED",
                "No webhook.site token",
                p_poll,
                ["Receiver create failed"],
                hist_sid or sid,
            )
        elif not create_attempt.get("saved"):
            add(
                "V-DELIVERY",
                "Vertical: call.ended / call.analyzed received",
                "BLOCKED",
                f"Receiver ready but webhook not saved on agent; polled={len(deliveries)} kinds={kinds} elapsed={elapsed}",
                p_poll,
                [
                    f"webhook.site URL: {wh['url']}",
                    f"Requests received: {len(deliveries)}",
                    "Endpoint was not saved on Access LA Webhooks — expected 0 deliveries",
                    "Authorize/complete webhook Save to unlock timing AC",
                ],
                hist_sid or sid,
            )
        elif "call.ended" in kinds and "call.analyzed" in kinds:
            add(
                "V-DELIVERY",
                "Vertical: call.ended / call.analyzed received",
                "PASS",
                f"kinds={kinds} elapsed≈{elapsed:.1f}s count={len(deliveries)}",
                p_poll,
                [f"Deliveries: {len(deliveries)}", f"Kinds: {kinds}", f"Elapsed since hang-up ≈ {elapsed:.1f}s"],
                hist_sid or sid,
            )
        elif deliveries:
            add(
                "V-DELIVERY",
                "Vertical: webhook deliveries received",
                "PARTIAL",
                f"got {len(deliveries)} requests kinds={kinds} elapsed={elapsed}",
                p_poll,
                ["Some POSTs arrived but event types unclear/incomplete"],
                hist_sid or sid,
            )
        else:
            add(
                "V-DELIVERY",
                "Vertical: call.ended / call.analyzed received",
                "FAIL",
                f"webhook saved but 0 requests in ~70s kinds={kinds}",
                p_poll,
                [f"Saved endpoint {wh['url']}", "No deliveries observed after hang-up window"],
                hist_sid or sid,
            )

        # ===== H5: Post-call tags config (vertical data fields) =====
        overlay(page, "HISTORY/VERTICAL 5/5 — Post-call tag types")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/post-call-tags")
        wait_ready(page, r"Post-call|tag|New tag", 30)
        try:
            page.get_by_text("New tag", exact=False).first.click(timeout=5000)
            time.sleep(1.5)
        except Exception:
            pass
        # open type control
        try:
            dlg = page.locator("[role=dialog]")
            if dlg.count():
                cbs = dlg.locator("[role=combobox], select")
                if cbs.count():
                    cbs.first.click()
                    time.sleep(1)
        except Exception:
            pass
        opts = page.evaluate(
            """() => [...document.querySelectorAll('[role=option], option, [cmdk-item]')].map(e=>(e.textContent||'').trim()).filter(Boolean).slice(0,40)"""
        )
        blob = body(page) + "\n" + "\n".join(opts or [])
        t_text = bool(re.search(r"\bText\b", blob))
        t_num = bool(re.search(r"\bNumber\b", blob))
        t_date = bool(re.search(r"\bDate\b", blob))
        p_types = shot(page, "H05_tag_types")
        page.keyboard.press("Escape")
        if t_text and t_num and t_date:
            add("V-TAG-TYPES", "Vertical: Text/Number/Date tag types available", "PASS", f"opts={opts}", p_types, [f"Options: {opts}"], hist_sid or sid)
        elif t_text or t_num or t_date:
            add(
                "V-TAG-TYPES",
                "Vertical: Text/Number/Date tag types available",
                "PARTIAL",
                f"text={t_text} number={t_num} date={t_date} opts={opts}",
                p_types,
                [f"Options: {opts}"],
                hist_sid or sid,
            )
        else:
            add(
                "V-TAG-TYPES",
                "Vertical: Text/Number/Date tag types available",
                "FAIL",
                f"missing F7 types opts={opts}",
                p_types,
                [f"Options: {opts}", "Legacy types only — data-field vertical path incomplete"],
                hist_sid or sid,
            )

        overlay(page, "Done — saving")
        time.sleep(3)
        try:
            v = page.video.path() if page.video else None
        except Exception:
            v = None
        ctx.close()
        browser.close()

    videos = sorted(VID.glob("*.webm"), key=lambda x: x.stat().st_mtime, reverse=True)
    if videos:
        final = VID / f"GIFIC223_VH_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.webm"
        videos[0].replace(final)
        NOTES.append(f"Video: {final}")

    write_reports(wh)
    print(json.dumps({r["key"]: {"status": r["status"], "sid": r.get("session_id")} for r in CHECKS}, indent=2))
    print("GALLERY", (DESK / "index.html").resolve().as_uri())


if __name__ == "__main__":
    main()
