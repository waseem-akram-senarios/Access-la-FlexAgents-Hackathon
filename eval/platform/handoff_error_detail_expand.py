#!/usr/bin/env python3
"""Open Trace → expand Errors/API detail panels (like dashboard error drawer) + highlight."""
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
OUT = ROOT / "eval/reports/handoff_issue_screens/detail_expanded"
OUT.mkdir(parents=True, exist_ok=True)

CASES = [
    {
        "key": "01_combined_geocode_fail",
        "sid": "6b1c2e9e93aab852e60727bd",
        "title": "KB OFF — both places in one geocode box",
        "issues": [
            "Expanded error: Status not_capable",
            "Reason: unsupported_request · No results were found",
            "sources: []",
            "API: geocode_address GET /geocode → 200 but empty usable result",
        ],
        "modes": [
            {
                "name": "error_result",
                "filters": ["Errors"],
                "expand": [
                    "No results were found",
                    "Recorded event",
                ],
                "highlight": [
                    "No results were found for this request.",
                    "Status",
                    "not_capable",
                    "Reason",
                    "unsupported_request",
                    "sources",
                    "Recorded event",
                ],
            },
            {
                "name": "api_geocode",
                "filters": ["API calls", "All"],
                "expand": [
                    "geocode_address",
                    "API request",
                    "Recorded event",
                ],
                "highlight": [
                    "geocode_address",
                    "GET /geocode",
                    "origin: 250 South 900 East; destination: nearest Walmart",
                    "No results were found",
                    "not_capable",
                    "sources",
                ],
            },
        ],
    },
    {
        "key": "04_one_place_only_fail",
        "sid": "6b1fa8941cab6a8c5bb00d36",
        "title": "KB OFF — only one place searched",
        "issues": [
            "Handoff detail: only Downtown Transit Center",
            "University Medical Center missing from search path",
            "No Trip Planner itinerary / still checking",
        ],
        "modes": [
            {
                "name": "handoff_detail",
                "filters": ["Agent and sub-agents", "All"],
                "expand": [
                    "Stops and Departures",
                    "Sub-agent call",
                    "Hand off",
                    "Recorded event",
                    "Downtown Transit Center",
                ],
                "highlight": [
                    "Downtown Transit Center",
                    "University Medical Center",
                    "Stops and Departures",
                    "Still checking",
                    "Hand off",
                    "Sub-agent call",
                ],
            },
            {
                "name": "api_or_errors",
                "filters": ["API calls", "Errors", "All"],
                "expand": [
                    "No results were found",
                    "API request",
                    "Recorded event",
                    "geocode",
                    "find_stop",
                ],
                "highlight": [
                    "not_capable",
                    "No results were found",
                    "sources",
                    "unsupported_request",
                    "API request",
                    "Downtown Transit Center",
                ],
            },
        ],
    },
    {
        "key": "03_place_lookup_noisy",
        "sid": "6b1c4bd6bbd2f0d51939194d",
        "title": "KB OFF — Place Lookup workaround (noisy)",
        "issues": [
            "Multiple Place Lookup handoffs expanded",
            "Repeated Still checking acknowledgements",
            "Trip Planner eventually used without query",
        ],
        "modes": [
            {
                "name": "handoffs",
                "filters": ["Agent and sub-agents"],
                "expand": [
                    "Place Lookup",
                    "Hand off",
                    "Recorded event",
                    "Trip Planner",
                    "Still checking",
                ],
                "highlight": [
                    "Place Lookup",
                    "Trip Planner",
                    "Still checking",
                    "Hand off",
                    "Sub-agent call",
                ],
            }
        ],
    },
]


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def click_filter(page, name: str) -> None:
    # Prefer exact chip button like "Errors 2"
    try:
        loc = page.locator("button").filter(has_text=re.compile(rf"^{re.escape(name)}\b", re.I))
        if loc.count():
            loc.first.click(timeout=2500)
            time.sleep(0.7)
            return
    except Exception:
        pass
    try:
        page.get_by_text(re.compile(rf"{re.escape(name)}\s*\d*", re.I)).first.click(timeout=2500)
        time.sleep(0.7)
    except Exception:
        pass


def click_text(page, text: str, max_n: int = 4) -> bool:
    try:
        loc = page.get_by_text(text, exact=False)
        n = min(loc.count(), max_n)
    except Exception:
        return False
    ok = False
    for i in range(n):
        try:
            el = loc.nth(i)
            el.scroll_into_view_if_needed(timeout=2500)
            time.sleep(0.15)
            el.click(timeout=2500, force=True)
            time.sleep(0.55)
            ok = True
        except Exception:
            continue
    return ok


def click_li_containing(page, needle: str) -> bool:
    try:
        lis = page.locator("li").filter(has_text=re.compile(needle, re.I))
        n = min(lis.count(), 5)
        for i in range(n):
            try:
                li = lis.nth(i)
                li.scroll_into_view_if_needed(timeout=2500)
                time.sleep(0.1)
                li.click(timeout=2500, force=True)
                time.sleep(0.7)
                return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def goto_trace(page, sid: str) -> None:
    url = f"{BASE}/organization/{ORG}/agent/{AGENT}/history/{sid}?view=trace"
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=45000)
    except Exception:
        pass
    time.sleep(1.2)
    ensure_logged_in(page)
    for _ in range(35):
        if "Loading organizations" not in body(page) and ("Trace" in body(page) or sid[:8] in body(page)):
            break
        time.sleep(1)
    try:
        page.get_by_role("tab", name=re.compile(r"Trace", re.I)).click(timeout=3000)
        time.sleep(0.6)
    except Exception:
        pass
    # Detailed toggle if present
    try:
        page.get_by_text("Detailed", exact=True).first.click(timeout=2000)
        time.sleep(0.4)
    except Exception:
        pass


def expand_mode(page, mode: dict) -> None:
    for f in mode.get("filters") or []:
        click_filter(page, f)
    for t in mode.get("expand") or []:
        # Prefer list-item rows (error/API rows) first
        if not click_li_containing(page, t):
            click_text(page, t)
        # Open JSON drawer
        if re.search(r"Recorded event|API request|Result", t, re.I):
            click_text(page, "Recorded event", max_n=2)
            time.sleep(0.4)


def boxes_for(page, texts: list[str], limit_each: int = 3) -> list[dict]:
    out = []
    for text in texts:
        try:
            loc = page.get_by_text(text, exact=False)
            n = min(loc.count(), limit_each)
        except Exception:
            continue
        for i in range(n):
            try:
                el = loc.nth(i)
                el.scroll_into_view_if_needed(timeout=1500)
                b = el.bounding_box()
                if not b or b["width"] < 2 or b["height"] < 2:
                    continue
                if b["width"] > 1450 and b["height"] > 350:
                    continue
                out.append(
                    {
                        "x": b["x"],
                        "y": b["y"],
                        "w": b["width"],
                        "h": min(b["height"], 220),
                        "label": text[:42],
                    }
                )
            except Exception:
                continue
    dedup = []
    for b in out:
        if any(abs(b["x"] - d["x"]) < 3 and abs(b["y"] - d["y"]) < 3 for d in dedup):
            continue
        dedup.append(b)
    return dedup[:14]


def fonts(scale: int):
    return (
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 13 * scale),
    )


def annotate(src: Path, dest: Path, case: dict, mode_name: str, boxes: list[dict], dpr: float, snip: str) -> None:
    img = Image.open(src).convert("RGBA")
    W, H = img.size
    scale = 2 if W >= 1800 else 1
    font, font_sm, font_lab = fonts(scale)
    lines = [
        case["title"],
        f"Session ID: {case['sid']}",
        f"Expanded panel: {mode_name}",
        "",
    ] + [f"• {i}" for i in case["issues"]]
    if snip:
        lines += ["", "Detail snippet:", snip[:280].replace("\n", " | ")]
    wrap_w = max(55, W // (9 * scale))
    tmp = Image.new("RGB", (W, 1400 * scale), "#111827")
    dr = ImageDraw.Draw(tmp)
    y = 12 * scale
    for i, line in enumerate(lines):
        color = "#fde68a" if i == 0 else ("#f8fafc" if i <= 2 else "#fecaca")
        fnt = font if i <= 1 else font_sm
        for wl in textwrap.wrap(line, wrap_w) or [""]:
            dr.text((14 * scale, y), wl, fill=color, font=fnt)
            y = dr.textbbox((14 * scale, y), wl, font=fnt)[3] + 4 * scale
    banner_h = y + 10 * scale
    banner = tmp.crop((0, 0, W, banner_h))

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for b in boxes:
        x1 = max(0, int(b["x"] * dpr) - 4)
        y1 = max(0, int(b["y"] * dpr) - 4)
        x2 = min(W - 1, int((b["x"] + b["w"]) * dpr) + 4)
        y2 = min(H - 1, int((b["y"] + b["h"]) * dpr) + 4)
        od.rectangle([x1, y1, x2, y2], outline=(220, 38, 38, 255), width=4 * scale)
        od.rectangle([x1, y1, x2, y2], fill=(220, 38, 38, 45))
        lab = b["label"]
        tb = od.textbbox((0, 0), lab, font=font_lab)
        lw, lh = tb[2] - tb[0] + 10 * scale, tb[3] - tb[1] + 6 * scale
        ly = max(0, y1 - lh - 2)
        od.rectangle([x1, ly, x1 + lw, ly + lh], fill=(127, 29, 29, 235))
        od.text((x1 + 4 * scale, ly + 2 * scale), lab, fill=(254, 226, 226, 255), font=font_lab)

    framed = Image.alpha_composite(img, overlay).convert("RGB")
    out = Image.new("RGB", (W, H + banner_h), (255, 255, 255))
    out.paste(banner, (0, 0))
    out.paste(framed, (0, banner_h))
    out.save(dest)
    print(f"wrote {dest.name} boxes={len(boxes)}", flush=True)


def detail_snip(page) -> str:
    try:
        return page.evaluate(
            """() => {
              const want=/Status|not_capable|unsupported_request|sources|Recorded event|geocode|Message|Reason|Hand off|origin:/i;
              const nodes=[...document.querySelectorAll('li, pre, code, div')];
              for (const n of nodes) {
                const t=(n.innerText||'').trim();
                if (t.length>80 && t.length<2500 && want.test(t) && /not_capable|sources|geocode|Hand off|unsupported/i.test(t))
                  return t.slice(0,900);
              }
              return '';
            }"""
        )
    except Exception:
        return ""


def capture_case(page, case: dict, dpr: float) -> list[dict]:
    rows = []
    for mode in case["modes"]:
        goto_trace(page, case["sid"])
        expand_mode(page, mode)
        time.sleep(0.6)
        snip = detail_snip(page)
        raw = OUT / f"{case['key']}__{mode['name']}_raw.png"
        page.screenshot(path=str(raw), type="png", full_page=False)
        boxes = boxes_for(page, mode["highlight"])
        # if Recorded event not visible enough, click again and reshoot
        if "Recorded event" in " ".join(mode.get("expand") or []) and "Recorded event" not in body(page):
            click_text(page, "No results were found")
            click_text(page, "Recorded event")
            time.sleep(0.5)
            page.screenshot(path=str(raw), type="png", full_page=False)
            boxes = boxes_for(page, mode["highlight"])
            snip = detail_snip(page) or snip
        dest = OUT / f"{case['key']}__{mode['name']}_HIGHLIGHTED.png"
        annotate(raw, dest, case, mode["name"], boxes, dpr, snip)
        rows.append(
            {
                "key": case["key"],
                "mode": mode["name"],
                "session_id": case["sid"],
                "url": f"{BASE}/organization/{ORG}/agent/{AGENT}/history/{case['sid']}?view=trace",
                "issues": case["issues"],
                "detail_snip": snip[:500],
                "boxes": len(boxes),
                "screenshot": str(dest.relative_to(ROOT)),
            }
        )
    return rows


def main() -> None:
    results = []
    dpr = 2.0
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-http2", "--force-device-scale-factor=2"],
        )
        page = browser.new_context(viewport={"width": 1600, "height": 1100}, device_scale_factor=2).new_page()
        staging_login(page)
        for case in CASES:
            print(f"\n=== {case['key']} ===", flush=True)
            try:
                results.extend(capture_case(page, case, dpr))
            except Exception as e:
                print(f"ERR {case['key']}: {e}", flush=True)
                results.append({"key": case["key"], "session_id": case["sid"], "error": str(e)})
        browser.close()

    (OUT / "MANIFEST.json").write_text(json.dumps(results, indent=2))
    lines = ["# Expanded error / API detail traces (clicked open)\n"]
    for r in results:
        lines.append(f"## {r.get('key')} / {r.get('mode')}")
        lines.append(f"- **Session ID:** `{r.get('session_id')}`")
        if r.get("url"):
            lines.append(f"- **Trace:** {r['url']}")
        for i in r.get("issues") or []:
            lines.append(f"- {i}")
        if r.get("detail_snip"):
            lines.append(f"\n```\n{r['detail_snip']}\n```\n")
        if r.get("screenshot"):
            lines.append(f"\n![]({Path(r['screenshot']).name})\n")
        if r.get("error"):
            lines.append(f"- ERROR: {r['error']}")
        lines.append("")
    (OUT / "README.md").write_text("\n".join(lines))
    print(json.dumps([{k: v for k, v in r.items() if k != "detail_snip"} for r in results], indent=2))
    print(f"Wrote {OUT}", flush=True)


if __name__ == "__main__":
    main()
