#!/usr/bin/env python3
"""Open staging conversation traces in detail, expand issue rows, screenshot + highlight."""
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
AGENT = "6b1973de19252fbfb3b6ea50"
OUT = ROOT / "eval/reports/handoff_issue_screens/detail"
OUT.mkdir(parents=True, exist_ok=True)

CASES = [
    {
        "key": "01_combined_geocode_fail",
        "sid": "6b1c2e9e93aab852e60727bd",
        "title": "KB OFF — both places in one geocode box",
        "issues": [
            "No free-text query on Trip Planner handoff",
            "geocode q combines origin + destination",
            "API empty [] → not_capable",
        ],
        "click_texts": ["Trip Planner", "geocode", "Errors", "not_capable", "No results"],
        "highlight": [
            "Trip Planner",
            "origin: 250 South 900 East; destination: nearest Walmart",
            "not_capable",
            "No results were found",
            "Errors",
            "nearest walmart",
            "Sub-agent call",
        ],
        "filter_errors": True,
    },
    {
        "key": "04_one_place_only_fail",
        "sid": "6b1fa8941cab6a8c5bb00d36",
        "title": "KB OFF — only one place searched",
        "issues": [
            "No query field on handoff",
            "Only Downtown Transit Center searched",
            "University Medical Center never searched",
            "No itinerary",
        ],
        "click_texts": ["Downtown Transit Center", "Stops and Departures", "Trip Planner", "Still checking"],
        "highlight": [
            "Downtown Transit Center",
            "University Medical Center",
            "Stops and Departures",
            "Still checking",
            "Sub-agent call",
        ],
        "filter_errors": False,
    },
    {
        "key": "03_place_lookup_noisy",
        "sid": "6b1c4bd6bbd2f0d51939194d",
        "title": "KB OFF — Place Lookup workaround (noisy)",
        "issues": [
            "Still no query on Trip Planner",
            "3x Place Lookup + Trip Planner",
            "Repeated Still checking…",
        ],
        "click_texts": ["Place Lookup", "Trip Planner", "Still checking"],
        "highlight": [
            "Place Lookup",
            "Still checking",
            "Trip Planner",
            "Sub-agent call",
        ],
        "filter_errors": False,
    },
    {
        "key": "05_kb_on_query_unused",
        "sid": "6b1fa8f07e193586b8d0badb",
        "title": "KB ON — query present but unused",
        "issues": [
            "query exists in schema but not filled",
            "Place Lookup workaround still used",
            "Still checking x3",
        ],
        "click_texts": ["Place Lookup", "Trip Planner", "Still checking"],
        "highlight": [
            "Place Lookup",
            "Still checking",
            "Trip Planner",
            "Sub-agent call",
        ],
        "filter_errors": False,
    },
]


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def goto_trace(page, sid: str) -> None:
    url = f"{BASE}/organization/{ORG}/agent/{AGENT}/history/{sid}?view=trace"
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=45000)
    except Exception:
        pass
    time.sleep(1.2)
    ensure_logged_in(page)
    for _ in range(40):
        b = body(page)
        if "Loading organizations" not in b and ("Trace" in b or "Conversation" in b or sid[:8] in b):
            break
        time.sleep(1)
    # ensure Trace tab
    try:
        page.get_by_role("tab", name=re.compile(r"Trace", re.I)).click(timeout=3000)
        time.sleep(0.8)
    except Exception:
        try:
            page.get_by_text("Trace", exact=True).first.click(timeout=3000)
            time.sleep(0.8)
        except Exception:
            pass


def clear_overlays(page) -> None:
    for _ in range(3):
        try:
            page.keyboard.press("Escape")
            time.sleep(0.15)
        except Exception:
            pass
    try:
        page.evaluate("()=>{const el=document.getElementById('qa-live'); if(el) el.remove();}")
    except Exception:
        pass


def try_click_text(page, text: str) -> bool:
    patterns = [text]
    if text == "Errors":
        patterns = [re.compile(r"Errors\s*\(?\d*\)?", re.I)]
    for pat in patterns:
        try:
            loc = page.get_by_text(pat, exact=False)
            n = min(loc.count(), 6)
            for i in range(n):
                item = loc.nth(i)
                try:
                    item.scroll_into_view_if_needed(timeout=2500)
                    time.sleep(0.15)
                    item.click(timeout=2500)
                    time.sleep(0.6)
                    return True
                except Exception:
                    continue
        except Exception:
            continue
    return False


def expand_details(page, click_texts: list[str], filter_errors: bool) -> None:
    if filter_errors:
        try_click_text(page, "Errors")
        time.sleep(0.5)
    for t in click_texts:
        try_click_text(page, t)
        time.sleep(0.35)
    # expand any visible "details" / chevrons near handoff rows
    try:
        buttons = page.locator("button, [role='button'], summary")
        n = min(buttons.count(), 40)
        for i in range(n):
            btn = buttons.nth(i)
            label = (btn.inner_text(timeout=500) or "")[:80]
            if re.search(r"expand|details|show|more|chevron|▼|▸|›", label, re.I):
                try:
                    btn.click(timeout=1000)
                    time.sleep(0.2)
                except Exception:
                    pass
    except Exception:
        pass


def boxes_for_texts(page, texts: list[str], limit_each: int = 3) -> list[dict]:
    out = []
    for text in texts:
        try:
            loc = page.get_by_text(text, exact=False)
            n = min(loc.count(), limit_each)
        except Exception:
            continue
        for i in range(n):
            try:
                item = loc.nth(i)
                item.scroll_into_view_if_needed(timeout=2000)
                time.sleep(0.1)
                b = item.bounding_box()
                if not b or b["width"] < 3 or b["height"] < 3:
                    continue
                # skip huge full-page matches
                if b["width"] > 1400 and b["height"] > 400:
                    continue
                out.append(
                    {
                        "x": b["x"],
                        "y": b["y"],
                        "w": b["width"],
                        "h": b["height"],
                        "label": text[:48],
                    }
                )
            except Exception:
                continue
    # de-dupe overlapping
    deduped = []
    for b in out:
        if any(abs(b["x"] - d["x"]) < 4 and abs(b["y"] - d["y"]) < 4 for d in deduped):
            continue
        deduped.append(b)
    return deduped[:12]


def fonts(scale: int):
    return (
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 16 * scale),
    )


def annotate(src: Path, dest: Path, case: dict, boxes: list[dict], dpr: float) -> None:
    img = Image.open(src).convert("RGBA")
    W, H = img.size
    scale = 2 if W >= 1800 else 1
    font, font_sm, font_lab = fonts(scale)
    banner_lines = [
        case["title"],
        f"Session ID: {case['sid']}",
        f"Agent: Sheldon (staging) · detail trace",
        "",
    ] + [f"• {i}" for i in case["issues"]]
    wrap_w = max(60, W // (9 * scale))
    tmp = Image.new("RGB", (W, 1200 * scale), "#111827")
    dr = ImageDraw.Draw(tmp)
    y = 14 * scale
    for i, line in enumerate(banner_lines):
        color = "#fde68a" if i == 0 else ("#f8fafc" if i == 1 else "#fecaca")
        fnt = font if i <= 1 else font_sm
        for wl in textwrap.wrap(line, wrap_w) or [""]:
            dr.text((16 * scale, y), wl, fill=color, font=fnt)
            y = dr.textbbox((16 * scale, y), wl, font=fnt)[3] + 5 * scale
    banner_h = y + 12 * scale
    banner = tmp.crop((0, 0, W, banner_h))

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for b in boxes:
        x1 = int(b["x"] * dpr) - 4
        y1 = int(b["y"] * dpr) - 4
        x2 = int((b["x"] + b["w"]) * dpr) + 4
        y2 = int((b["y"] + b["h"]) * dpr) + 4
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(W - 1, x2), min(H - 1, y2)
        od.rectangle([x1, y1, x2, y2], outline=(220, 38, 38, 255), width=4 * scale)
        od.rectangle([x1, y1, x2, y2], fill=(220, 38, 38, 40))
        label = b.get("label") or "ISSUE"
        tb = od.textbbox((0, 0), label, font=font_lab)
        lw, lh = tb[2] - tb[0] + 10 * scale, tb[3] - tb[1] + 8 * scale
        ly = max(0, y1 - lh - 2)
        od.rectangle([x1, ly, x1 + lw, ly + lh], fill=(127, 29, 29, 230))
        od.text((x1 + 5 * scale, ly + 3 * scale), label, fill=(254, 226, 226, 255), font=font_lab)

    framed = Image.alpha_composite(img, overlay).convert("RGB")
    out = Image.new("RGB", (W, H + banner_h), (255, 255, 255))
    out.paste(banner, (0, 0))
    out.paste(framed, (0, banner_h))
    out.save(dest, format="PNG")
    print(f"wrote {dest} boxes={len(boxes)} size={out.size}", flush=True)


def capture_case(page, case: dict, dpr: float) -> dict:
    goto_trace(page, case["sid"])
    clear_overlays(page)
    expand_details(page, case["click_texts"], case.get("filter_errors", False))
    time.sleep(0.8)

    raw = OUT / f"{case['key']}_DETAIL_raw.png"
    page.screenshot(path=str(raw), type="png", full_page=False)

    boxes = boxes_for_texts(page, case["highlight"])
    # if few boxes, scroll mid-trace and re-measure
    if len(boxes) < 2:
        try:
            page.mouse.wheel(0, 700)
            time.sleep(0.5)
            expand_details(page, case["click_texts"], False)
            page.screenshot(path=str(raw), type="png", full_page=False)
            boxes = boxes_for_texts(page, case["highlight"])
        except Exception:
            pass

    highlighted = OUT / f"{case['key']}_DETAIL_HIGHLIGHTED.png"
    annotate(raw, highlighted, case, boxes, dpr)

    # second shot scrolled to handoff area
    try:
        for needle in case["click_texts"][:2]:
            try_click_text(page, needle)
        time.sleep(0.4)
        raw2 = OUT / f"{case['key']}_DETAIL_raw_scroll.png"
        page.screenshot(path=str(raw2), type="png", full_page=False)
        boxes2 = boxes_for_texts(page, case["highlight"])
        highlighted2 = OUT / f"{case['key']}_DETAIL_HIGHLIGHTED_scroll.png"
        annotate(raw2, highlighted2, case, boxes2, dpr)
    except Exception as e:
        highlighted2 = None
        print(f"scroll shot skip: {e}", flush=True)

    return {
        "key": case["key"],
        "session_id": case["sid"],
        "url": f"{BASE}/organization/{ORG}/agent/{AGENT}/history/{case['sid']}?view=trace",
        "issues": case["issues"],
        "boxes": len(boxes),
        "screenshot": str(highlighted.relative_to(ROOT)),
        "screenshot_scroll": str(highlighted2.relative_to(ROOT)) if highlighted2 else None,
    }


def main() -> None:
    results = []
    dpr = 2.0
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-http2", "--force-device-scale-factor=2"],
        )
        context = browser.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=2)
        page = context.new_page()
        staging_login(page)
        for case in CASES:
            print(f"\n=== {case['key']} {case['sid']} ===", flush=True)
            try:
                results.append(capture_case(page, case, dpr))
            except Exception as e:
                print(f"FAIL {case['key']}: {e}", flush=True)
                results.append({"key": case["key"], "session_id": case["sid"], "error": str(e)})
        browser.close()

    manifest = OUT / "MANIFEST.json"
    manifest.write_text(json.dumps(results, indent=2))
    readme = OUT / "README.md"
    lines = ["# Handoff issue DETAIL traces (expanded + highlighted)\n"]
    for r in results:
        lines.append(f"## {r.get('key')}")
        lines.append(f"- **Session ID:** `{r.get('session_id')}`")
        if r.get("url"):
            lines.append(f"- **Trace:** {r['url']}")
        for issue in r.get("issues") or []:
            lines.append(f"- {issue}")
        if r.get("screenshot"):
            lines.append(f"\n![]({Path(r['screenshot']).name})\n")
        if r.get("screenshot_scroll"):
            lines.append(f"\n![]({Path(r['screenshot_scroll']).name})\n")
        if r.get("error"):
            lines.append(f"- ERROR: {r['error']}")
        lines.append("")
    readme.write_text("\n".join(lines))
    print(json.dumps(results, indent=2))
    print(f"\nWrote {OUT}", flush=True)


if __name__ == "__main__":
    main()
