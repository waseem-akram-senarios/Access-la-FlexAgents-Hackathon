#!/usr/bin/env python3
"""Make easy-to-read issue screenshots: 1 clear problem + short plain-English callouts."""
from __future__ import annotations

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
AGENT = "6b1973de19252fbfb3b6ea50"
OUT = ROOT / "eval/reports/handoff_issue_screens/easy_read"
OUT.mkdir(parents=True, exist_ok=True)
DPR = 2.0


def font(size: int, bold: bool = False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(f"/usr/share/fonts/truetype/dejavu/{name}", size)


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def open_trace(page, sid: str) -> None:
    page.goto(
        f"{BASE}/organization/{ORG}/agent/{AGENT}/history/{sid}?view=trace",
        wait_until="domcontentloaded",
        timeout=120000,
    )
    try:
        page.wait_for_load_state("networkidle", timeout=45000)
    except Exception:
        pass
    time.sleep(1.0)
    ensure_logged_in(page)
    try:
        page.get_by_role("tab", name=re.compile(r"Trace", re.I)).click(timeout=3000)
        time.sleep(0.5)
    except Exception:
        pass
    try:
        page.get_by_text("Detailed", exact=True).first.click(timeout=2000)
        time.sleep(0.3)
    except Exception:
        pass


def click_chip(page, name: str) -> None:
    loc = page.locator("button").filter(has_text=re.compile(rf"^{re.escape(name)}\b", re.I))
    if loc.count():
        loc.first.click(timeout=2500)
        time.sleep(0.55)


def click_li(page, needle: str) -> bool:
    lis = page.locator("li").filter(has_text=re.compile(needle, re.I))
    for i in range(min(lis.count(), 6)):
        try:
            li = lis.nth(i)
            li.scroll_into_view_if_needed(timeout=2000)
            li.click(timeout=2500, force=True)
            time.sleep(0.65)
            return True
        except Exception:
            continue
    return False


def find_boxes(page, texts: list[str], limit_each: int = 2) -> list[dict]:
    out = []
    for text in texts:
        loc = page.get_by_text(text, exact=False)
        try:
            n = min(loc.count(), limit_each)
        except Exception:
            continue
        for i in range(n):
            try:
                el = loc.nth(i)
                el.scroll_into_view_if_needed(timeout=1500)
                b = el.bounding_box()
                if not b or b["width"] < 3 or b["height"] < 3:
                    continue
                if b["width"] > 1400 and b["height"] > 300:
                    continue
                out.append(
                    {
                        "x": b["x"],
                        "y": b["y"],
                        "w": b["width"],
                        "h": min(b["height"], 180),
                        "label": text[:40],
                    }
                )
            except Exception:
                continue
    ded = []
    for b in out:
        if any(abs(b["x"] - d["x"]) < 4 and abs(b["y"] - d["y"]) < 4 for d in ded):
            continue
        ded.append(b)
    return ded


def make_easy(
    raw: Path,
    dest: Path,
    *,
    issue_title: str,
    session_id: str,
    plain: list[str],
    boxes: list[dict],
    callouts: list[tuple[str, str]],
) -> None:
    """plain = short English bullets; callouts = [(number, explanation)] tied to boxes order."""
    img = Image.open(raw).convert("RGBA")
    W, H = img.size
    # Prefer readable scale based on image width
    s = 2 if W >= 1800 else 1

    # Left explanation panel (fixed readable width)
    panel_w = int(W * 0.34)
    panel = Image.new("RGB", (panel_w, H), "#0f172a")
    pd = ImageDraw.Draw(panel)
    title_f = font(22 * s, True)
    body_f = font(16 * s, False)
    small_f = font(14 * s, False)
    badge_f = font(18 * s, True)

    y = 18 * s
    # FAIL badge
    pd.rectangle([16 * s, y, 16 * s + 90 * s, y + 36 * s], fill="#dc2626")
    pd.text((28 * s, y + 6 * s), "ISSUE", fill="white", font=badge_f)
    y += 50 * s

    for line in textwrap.wrap(issue_title, max(22, panel_w // (11 * s))) or [""]:
        pd.text((16 * s, y), line, fill="#fde68a", font=title_f)
        y = pd.textbbox((16 * s, y), line, font=title_f)[3] + 6 * s

    y += 8 * s
    pd.text((16 * s, y), f"Session: {session_id}", fill="#94a3b8", font=small_f)
    y = pd.textbbox((16 * s, y), f"Session: {session_id}", font=small_f)[3] + 16 * s

    pd.text((16 * s, y), "What is wrong", fill="#f8fafc", font=title_f)
    y = pd.textbbox((16 * s, y), "What is wrong", font=title_f)[3] + 10 * s
    for p in plain:
        for wl in textwrap.wrap(f"• {p}", max(24, panel_w // (9 * s))) or [""]:
            pd.text((16 * s, y), wl, fill="#fecaca", font=body_f)
            y = pd.textbbox((16 * s, y), wl, font=body_f)[3] + 5 * s
        y += 4 * s

    y += 12 * s
    pd.text((16 * s, y), "Look at the red boxes", fill="#f8fafc", font=title_f)
    y = pd.textbbox((16 * s, y), "Look at the red boxes", font=title_f)[3] + 10 * s
    for num, text in callouts:
        # number circle-ish
        pd.ellipse([16 * s, y, 16 * s + 28 * s, y + 28 * s], fill="#dc2626")
        pd.text((24 * s, y + 3 * s), str(num), fill="white", font=badge_f)
        tx = 52 * s
        for wl in textwrap.wrap(text, max(20, (panel_w - 60 * s) // (9 * s))) or [""]:
            pd.text((tx, y), wl, fill="#e2e8f0", font=body_f)
            y = pd.textbbox((tx, y), wl, font=body_f)[3] + 4 * s
        y += 10 * s

    # Draw boxes on screenshot with numbered markers only (not noisy labels)
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for i, b in enumerate(boxes[: len(callouts)], start=1):
        x1 = max(0, int(b["x"] * DPR) - 6)
        y1 = max(0, int(b["y"] * DPR) - 6)
        x2 = min(W - 1, int((b["x"] + b["w"]) * DPR) + 6)
        y2 = min(H - 1, int((b["y"] + b["h"]) * DPR) + 6)
        od.rectangle([x1, y1, x2, y2], outline=(220, 38, 38, 255), width=5 * s)
        od.rectangle([x1, y1, x2, y2], fill=(220, 38, 38, 35))
        # number badge
        r = 18 * s
        od.ellipse([x1 - 2, max(0, y1 - 2 * r), x1 - 2 + 2 * r, max(0, y1 - 2 * r) + 2 * r], fill=(220, 38, 38, 255))
        od.text((x1 + 8 * s, max(0, y1 - 2 * r) + 4 * s), str(i), fill=(255, 255, 255, 255), font=badge_f)

    framed = Image.alpha_composite(img, overlay).convert("RGB")
    out = Image.new("RGB", (panel_w + W, H), "#0f172a")
    out.paste(panel, (0, 0))
    out.paste(framed, (panel_w, 0))
    # divider
    ImageDraw.Draw(out).rectangle([panel_w - 3, 0, panel_w, H], fill="#f59e0b")
    out.save(dest)
    print(f"wrote {dest} size={out.size}", flush=True)


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-http2", "--force-device-scale-factor=2"],
        )
        page = browser.new_context(viewport={"width": 1500, "height": 1000}, device_scale_factor=2).new_page()
        staging_login(page)

        # -------- ISSUE 1: combined geocode / not_capable --------
        sid1 = "6b1c2e9e93aab852e60727bd"
        open_trace(page, sid1)
        click_chip(page, "Errors")
        click_li(page, "No results were found")
        try:
            page.get_by_text("Recorded event", exact=False).first.click(timeout=2500)
            time.sleep(0.5)
        except Exception:
            pass
        raw1 = OUT / "01_raw.png"
        page.screenshot(path=str(raw1), full_page=False)
        boxes1 = find_boxes(
            page,
            [
                "No results were found for this request.",
                "not_capable",
                "unsupported_request",
                "sources",
            ],
            limit_each=1,
        )
        # Prefer one box per callout concept
        pick1 = []
        for key in ["No results were found for this request.", "not_capable", "sources"]:
            hit = next((b for b in boxes1 if key.lower() in b["label"].lower() or b["label"] in key), None)
            if hit:
                pick1.append(hit)
            elif boxes1:
                pick1.append(boxes1[min(len(pick1), len(boxes1) - 1)])
        make_easy(
            raw1,
            OUT / "01_EXACT_ISSUE_easy.png",
            issue_title="Trip Planner returned not_capable (no trip)",
            session_id=sid1,
            plain=[
                "Knowledge Search was OFF, so handoff had no free-text query.",
                "Trip Planner searched badly and found nothing useful.",
                "Final status became not_capable — caller got no itinerary.",
            ],
            boxes=pick1[:3],
            callouts=[
                ("1", "Error message: no results found"),
                ("2", "Status = not_capable (failed)"),
                ("3", "sources = [] (empty)"),
            ],
        )

        # API q root cause shot
        click_chip(page, "All")
        click_chip(page, "API calls")
        click_li(page, "geocode_address")
        try:
            page.get_by_text("Recorded event", exact=False).first.click(timeout=2500)
            time.sleep(0.6)
        except Exception:
            pass
        # ensure q visible: scroll to text if present
        try:
            page.get_by_text("origin: 250 South 900 East", exact=False).first.scroll_into_view_if_needed(timeout=3000)
            time.sleep(0.3)
        except Exception:
            pass
        raw1b = OUT / "01b_api_raw.png"
        page.screenshot(path=str(raw1b), full_page=False)
        boxes1b = find_boxes(
            page,
            [
                'origin: 250 South 900 East; destination: nearest Walmart',
                "geocode_address",
                "GET /geocode",
            ],
            limit_each=1,
        )
        if not boxes1b:
            boxes1b = find_boxes(page, ["geocode_address", "q", "/geocode"], limit_each=1)
        make_easy(
            raw1b,
            OUT / "01b_ROOT_CAUSE_easy.png",
            issue_title="Root cause: both places in ONE geocode box",
            session_id=sid1,
            plain=[
                "Exact bug in API request q field.",
                'q = "origin: 250 South 900 East; destination: nearest Walmart"',
                "One search string for two places → empty / useless geocode → fail.",
            ],
            boxes=boxes1b[:2] or pick1[:2],
            callouts=[
                ("1", "Bad geocode q: origin + destination combined"),
                ("2", "API geocode call (looks 200 but search is wrong)"),
            ],
        )

        # -------- ISSUE 2: one place only --------
        sid4 = "6b1fa8941cab6a8c5bb00d36"
        open_trace(page, sid4)
        click_chip(page, "All")
        click_li(page, "Downtown Transit Center")
        try:
            page.get_by_text("University Medical Center", exact=False).first.scroll_into_view_if_needed(timeout=2000)
        except Exception:
            pass
        raw4 = OUT / "04_raw.png"
        page.screenshot(path=str(raw4), full_page=False)
        boxes4 = find_boxes(
            page,
            [
                "Downtown Transit Center",
                "University Medical Center",
                "Stops and Departures",
                "Still checking",
            ],
            limit_each=1,
        )
        # order: caller both places, then only downtown path, then still checking
        ordered4 = []
        for key in ["University Medical Center", "Downtown Transit Center", "Still checking"]:
            hit = next((b for b in boxes4 if key.lower() in b["label"].lower()), None)
            if hit:
                ordered4.append(hit)
        if len(ordered4) < 2:
            ordered4 = boxes4[:3]
        make_easy(
            raw4,
            OUT / "04_EXACT_ISSUE_easy.png",
            issue_title="Only ONE place was searched",
            session_id=sid4,
            plain=[
                "Caller asked: Downtown Transit Center → University Medical Center.",
                "Agent/Stops path only worked on Downtown.",
                "Destination never fully searched → no trip itinerary.",
            ],
            boxes=ordered4[:3],
            callouts=[
                ("1", "Caller asked for TWO places"),
                ("2", "Only Downtown got searched"),
                ("3", "Still checking / no itinerary"),
            ],
        )

        # -------- ISSUE 3: noisy workaround --------
        sid3 = "6b1c4bd6bbd2f0d51939194d"
        open_trace(page, sid3)
        click_chip(page, "Agent and sub-agents")
        click_li(page, "Place Lookup")
        raw3 = OUT / "03_raw.png"
        page.screenshot(path=str(raw3), full_page=False)
        boxes3 = find_boxes(page, ["Place Lookup", "Still checking", "Trip Planner"], limit_each=2)
        # keep first of each
        ordered3 = []
        for key in ["Place Lookup", "Still checking", "Trip Planner"]:
            hit = next((b for b in boxes3 if key.lower() in b["label"].lower()), None)
            if hit:
                ordered3.append(hit)
        make_easy(
            raw3,
            OUT / "03_EXACT_ISSUE_easy.png",
            issue_title="Noisy workaround (extra handoffs)",
            session_id=sid3,
            plain=[
                "Still no free-text query on Trip Planner.",
                "Main agent calls Place Lookup many times first.",
                "Caller hears repeated “Still checking…” — messy UX.",
            ],
            boxes=ordered3[:3],
            callouts=[
                ("1", "Extra Place Lookup handoffs"),
                ("2", "Repeated Still checking…"),
                ("3", "Trip Planner only after workaround"),
            ],
        )

        browser.close()

    # README
    readme = OUT / "README.md"
    readme.write_text(
        """# Easy-to-read handoff issues

Each image has a left panel: **what is wrong** + numbered red boxes on the Trace.

## Exact issues

1. **`01_EXACT_ISSUE_easy.png`** — Trip Planner ends `not_capable` / empty sources  
   Session: `6b1c2e9e93aab852e60727bd`

2. **`01b_ROOT_CAUSE_easy.png`** — Root cause in API: both places in one geocode `q`  
   Same session

3. **`04_EXACT_ISSUE_easy.png`** — Only one place searched (destination dropped)  
   Session: `6b1fa8941cab6a8c5bb00d36`

4. **`03_EXACT_ISSUE_easy.png`** — Noisy Place Lookup workaround + “Still checking…”  
   Session: `6b1c4bd6bbd2f0d51939194d`
"""
    )
    print(f"Wrote {OUT}", flush=True)


if __name__ == "__main__":
    main()
