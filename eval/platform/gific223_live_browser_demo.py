#!/usr/bin/env python3
"""Full visible browser demo for GIFIC-223 — Session ID always on screen."""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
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
VID = OUT / "videos_live"
EV = OUT / "evidence_live"
DESK = Path("/home/senarios/Desktop/GIFIC223_vertical_history")
for d in (OUT, VID, EV, DESK):
    d.mkdir(parents=True, exist_ok=True)


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def capture_sid(page) -> str | None:
    m = re.search(r"\bCall\s+([0-9a-f]{16,})\b", body(page), re.I)
    if m:
        return m.group(1)
    m = re.search(r"/history/([a-f0-9]{16,})", page.url)
    return m.group(1) if m else None


def banner(page, step: str, detail: str, sid: str | None) -> None:
    """Big full-width banner + Session ID chip always visible."""
    try:
        page.evaluate(
            """({step, detail, sid}) => {
  let el = document.getElementById('qa-live');
  if (!el) {
    el = document.createElement('div');
    el.id = 'qa-live';
    el.style.cssText = [
      'position:fixed','top:0','left:0','right:0','z-index:2147483647',
      'background:linear-gradient(90deg,#020617,#0f172a 40%,#1e3a8a)',
      'color:#f8fafc','padding:14px 18px','font:700 16px/1.35 Arial,sans-serif',
      'box-shadow:0 10px 30px rgba(0,0,0,.45)','border-bottom:5px solid #22d3ee'
    ].join(';');
    document.body.appendChild(el);
  }
  const sidHtml = sid
    ? `<div style="margin-top:8px;display:inline-block;background:#fbbf24;color:#111;padding:6px 12px;border-radius:8px;font:800 15px/1.2 monospace">SESSION ID: ${sid}</div>`
    : `<div style="margin-top:8px;opacity:.85;font-size:13px">SESSION ID: (waiting for Test call…)</div>`;
  el.innerHTML = `
    <div style="opacity:.9;font-size:12px;letter-spacing:.04em">GIFIC-223 · VERTICAL + HISTORY · FULL BROWSER</div>
    <div style="font-size:18px;margin-top:4px">${step}</div>
    <div style="font-weight:600;opacity:.95;margin-top:4px;font-size:14px">${detail}</div>
    ${sidHtml}`;
}""",
            {"step": step[:120], "detail": detail[:200], "sid": sid or ""},
        )
    except Exception:
        pass


def goto(page, path: str) -> None:
    url = path if path.startswith("http") else BASE + path
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    time.sleep(1.2)
    ensure_logged_in(page)


def shot(page, name: str) -> Path:
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), type="png")
    # also desktop
    page.screenshot(path=str(DESK / f"LIVE_{name}.png"), type="png")
    return p


def main() -> None:
    sid: str | None = None
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            slow_mo=350,  # slower so you can watch
            args=[
                "--no-sandbox",
                "--disable-http2",
                "--start-maximized",
                "--window-position=0,0",
            ],
        )
        ctx = browser.new_context(
            no_viewport=True,  # full browser window
            record_video_dir=str(VID),
            record_video_size={"width": 1600, "height": 900},
        )
        page = ctx.new_page()
        try:
            page.set_viewport_size({"width": 1600, "height": 900})
        except Exception:
            pass

        banner(page, "Logging in…", "Staging dashboard — watch this Chrome window", None)
        staging_login(page)
        banner(page, "STEP 1/5 — Webhooks (vertical start)", "Access LA → Integration → Webhooks", sid)
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
        time.sleep(2)
        banner(page, "STEP 1/5 — Webhooks page", "Empty state / New Webhook — F7 delivery config lives here", sid)
        time.sleep(3)
        shot(page, "01_webhooks")

        banner(page, "STEP 2/5 — Start live Test call", "Will capture Session ID from Call <hex>", sid)
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
        time.sleep(1.5)
        started = ensure_call_started(page)
        time.sleep(2)
        sid = capture_sid(page)
        banner(
            page,
            "STEP 2/5 — LIVE CALL RUNNING",
            f"started={started} — Session ID is shown in yellow below",
            sid,
        )
        time.sleep(2)
        if started:
            say(page, "Hi Jenny. This is a vertical and history live browser demo. Please confirm.")
            time.sleep(3)
            sid = capture_sid(page) or sid
            banner(page, "STEP 2/5 — Message sent", "Waiting for agent reply — Session ID locked in yellow badge", sid)
            time.sleep(4)
        shot(page, "02_live_call")

        # end
        ended = False
        for sel in ("button:has-text('End')", "button:has-text('Hang up')", "button:has-text('End call')"):
            try:
                if page.locator(sel).count():
                    page.locator(sel).first.click(timeout=2500)
                    ended = True
                    break
            except Exception:
                pass
        banner(page, "STEP 2/5 — Call ended", f"Hang-up clicked={ended}", sid)
        time.sleep(3)

        banner(page, "STEP 3/5 — HISTORY detail", "Open conversation after hang-up (vertical continue)", sid)
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/history")
        time.sleep(2)
        try:
            page.get_by_text("Web call", exact=False).first.click(timeout=5000)
            time.sleep(2.5)
        except Exception:
            pass
        sid = capture_sid(page) or sid
        banner(page, "STEP 3/5 — History conversation open", "Transcript / Tags / Export path", sid)
        time.sleep(2)
        for label in ("Tags", "Transcript", "Usage"):
            try:
                if page.get_by_text(label, exact=False).count():
                    page.get_by_text(label, exact=False).first.click()
                    banner(page, f"STEP 3/5 — History › {label}", "Inspecting tab for F7 data fields / export orientation", sid)
                    time.sleep(2)
            except Exception:
                pass
        shot(page, "03_history")

        banner(page, "STEP 4/5 — HISTORY Session ID search", f"Searching Call ID {sid}", sid)
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/history")
        time.sleep(2)
        box = page.locator('input[aria-label*="Search" i], input[placeholder*="Search" i]')
        if box.count() and sid:
            box.first.fill("")
            box.first.fill(sid)
            time.sleep(1)
            box.first.press("Enter")
            time.sleep(3)
        empty = "No conversations match" in body(page)
        banner(
            page,
            "STEP 4/5 — Search result",
            "FAIL if empty — same bug as GIFIC-213" if empty else "Conversation found by Session ID",
            sid,
        )
        time.sleep(4)
        shot(page, "04_sid_search")

        banner(page, "STEP 5/5 — Post-call tags types", "Check Text / Number / Date for F7", sid)
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/post-call-tags")
        time.sleep(2)
        try:
            page.get_by_text("New tag", exact=False).first.click(timeout=4000)
            time.sleep(2)
        except Exception:
            pass
        banner(page, "STEP 5/5 — New tag dialog", "Looking for Text / Number / Date answer types", sid)
        time.sleep(4)
        shot(page, "05_tag_types")
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass

        banner(page, "DONE", f"Full browser demo finished — Session ID {sid}", sid)
        time.sleep(6)
        (OUT / "LIVE_DEMO_SESSION.txt").write_text(
            f"session_id={sid}\nat={datetime.now(timezone.utc).isoformat()}\n", encoding="utf-8"
        )
        (DESK / "LIVE_SESSION_ID.txt").write_text(f"{sid}\n", encoding="utf-8")

        try:
            v = page.video.path() if page.video else None
        except Exception:
            v = None
        ctx.close()
        browser.close()

    videos = sorted(VID.glob("*.webm"), key=lambda p: p.stat().st_mtime, reverse=True)
    if videos:
        final = VID / f"LIVE_FULL_BROWSER_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.webm"
        videos[0].replace(final)
        print("VIDEO", final)
    print("SESSION_ID", sid)
    print("EXPLAINED", (DESK / "EXPLAINED.html").resolve().as_uri())


if __name__ == "__main__":
    main()
