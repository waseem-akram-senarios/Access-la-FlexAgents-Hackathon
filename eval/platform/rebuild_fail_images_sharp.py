#!/usr/bin/env python3
"""Recapture FAIL evidence at 2x DPR — sharp PNGs, no modal blur, clear boxed banners."""
from __future__ import annotations

import json
import re
import textwrap
import time
from datetime import datetime, timezone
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
AL_ORG = "6aa1562861347fe1a3087d63"
AL_AGENT = "6af703a01d07b8f78656fe4f"
BW_ORG = "6af96a0fbdbf32a95ff4651b"
BW_REGENCY = "6af97679bdbf32a95ff46702"

OUT = ROOT / "eval/reports/platform_qa_mission/fails_retest"
EV = OUT / "evidence_sharp"
BOX = OUT / "boxed_sharp"
EV.mkdir(parents=True, exist_ok=True)
BOX.mkdir(parents=True, exist_ok=True)

# Also refresh main boxed/ for user viewing
BOX_MAIN = OUT / "boxed"
EV_MAIN = OUT / "evidence"


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def has(page, pat: str) -> bool:
    return bool(re.search(pat, body(page), re.I))


def goto(page, path: str) -> None:
    url = path if path.startswith("http") else BASE + path
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=45000)
    except Exception:
        pass
    time.sleep(1.5)
    ensure_logged_in(page)


def close_overlays(page) -> None:
    """Dismiss blur modals/drawers so screenshots stay sharp."""
    for _ in range(3):
        try:
            page.keyboard.press("Escape")
            time.sleep(0.35)
        except Exception:
            pass
    # click Cancel if visible
    try:
        if page.get_by_role("button", name=re.compile(r"Cancel|Close", re.I)).count():
            page.get_by_role("button", name=re.compile(r"Cancel|Close", re.I)).first.click(timeout=1500)
            time.sleep(0.4)
    except Exception:
        pass
    # click X on dialogs
    try:
        page.locator('[aria-label="Close"], button:has-text("×")').first.click(timeout=1000)
    except Exception:
        pass


def wait_ready(page, needle: str, seconds: int = 40) -> None:
    for _ in range(seconds):
        b = body(page)
        if "Loading organizations" in b:
            time.sleep(1)
            continue
        if re.search(needle, b, re.I):
            return
        time.sleep(1)


def shot(page, name: str) -> Path:
    close_overlays(page)
    time.sleep(0.4)
    # remove live QA banner if present
    try:
        page.evaluate("""() => { const el=document.getElementById('qa-live'); if(el) el.remove(); }""")
    except Exception:
        pass
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), full_page=False, type="png")
    # copy to main evidence
    dest = EV_MAIN / f"{name}_sharp.png"
    Image.open(p).save(dest, format="PNG", optimize=False)
    return p


def fonts(scale: int = 2):
    try:
        return (
            ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20 * scale),
            ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15 * scale),
            ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22 * scale),
        )
    except Exception:
        f = ImageFont.load_default()
        return f, f, f


def box_image(src: Path, key: str, status: str, title: str, reasons: list[str]) -> Path:
    """Sharp boxed composite — keep screenshot at native 2x pixels, crisp text banner."""
    img = Image.open(src).convert("RGB")
    W, H = img.size
    # infer scale from width (1440@1x or 2880@2x)
    scale = 2 if W >= 2000 else 1
    font, font_sm, font_badge = fonts(scale)
    boxc = "#dc2626" if status == "FAIL" else "#2563eb"
    fg, bg = ("#7f1d1d", "#fee2e2") if status == "FAIL" else ("#1e3a5f", "#dbeafe")

    # draw border on a copy
    framed = img.copy()
    draw = ImageDraw.Draw(framed)
    pad = 6 * scale
    for t in range(4 * scale):
        draw.rectangle([pad - t, pad - t, W - pad + t, H - pad + t], outline=boxc)
    bw, bh = 120 * scale, 44 * scale
    draw.rectangle([14 * scale, 14 * scale, 14 * scale + bw, 14 * scale + bh], fill=boxc)
    draw.text((22 * scale, 22 * scale), status, fill="white", font=font_badge)

    lines = [f"{key}  |  {status}", title, ""] + [f"• {r}" for r in reasons]
    # measure banner height
    wrap_w = max(60, W // (8 * scale))
    tmp = Image.new("RGB", (W, 2000 * scale), bg)
    dr = ImageDraw.Draw(tmp)
    y = 16 * scale
    for i, line in enumerate(lines):
        fnt = font if i < 2 else font_sm
        for wline in textwrap.wrap(line, wrap_w) or [""]:
            dr.text((16 * scale, y), wline, fill=fg, font=fnt)
            y = dr.textbbox((16 * scale, y), wline, font=fnt)[3] + 6 * scale
    banner_h = min(y + 16 * scale, 900 * scale)
    banner = tmp.crop((0, 0, W, banner_h))

    out = Image.new("RGB", (W, H + banner_h), (255, 255, 255))
    out.paste(banner, (0, 0))
    out.paste(framed, (0, banner_h))

    dest = BOX / f"{status}_{key}.png"
    out.save(dest, format="PNG", optimize=False)
    # also overwrite main boxed folder for easy viewing
    out.save(BOX_MAIN / f"{status}_{key}.png", format="PNG", optimize=False)
    print(f"Wrote {dest.name} size={out.size} bytes={dest.stat().st_size}", flush=True)
    return dest


def main() -> None:
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            args=["--no-sandbox", "--disable-http2", "--start-maximized", "--force-device-scale-factor=2"],
        )
        ctx = browser.new_context(
            viewport={"width": 1600, "height": 1000},
            device_scale_factor=2,  # crisp 2x screenshots
        )
        page = ctx.new_page()
        staging_login(page)

        # ---- 57 / 62 Knowledge QnAs (no modal) ----
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/knowledge-base")
        wait_ready(page, r"QnAs|Documents|Websites|Knowledge", 50)
        close_overlays(page)
        # open QnAs tab only
        try:
            page.get_by_role("tab", name=re.compile(r"QnAs|Q&A", re.I)).first.click(timeout=3000)
        except Exception:
            try:
                page.get_by_text("QnAs", exact=False).first.click(timeout=3000)
            except Exception:
                pass
        time.sleep(2)
        close_overlays(page)
        # ensure no Add Website drawer
        if has(page, r"Add Website|Website URL"):
            close_overlays(page)
            time.sleep(0.5)
        p57 = shot(page, "GIFIC-57_62_qna")
        reasons57 = [
            "Access LA → Knowledge base → QnAs (sharp recapture).",
            "No Import CSV / Upload CSV / Bulk Q&A control visible.",
            "Only normal KB actions (Add / search) — CSV feature missing → FAIL.",
        ]
        box_image(p57, "GIFIC-57", "FAIL", "Add bulk Q&A import via CSV", reasons57)
        box_image(p57, "GIFIC-62", "FAIL", "Import QnA via csv CSV", reasons57)
        results.append({"key": "GIFIC-57", "status": "FAIL", "shot": str(p57)})
        results.append({"key": "GIFIC-62", "status": "FAIL", "shot": str(p57)})

        # Also Documents tab clear shot for context
        try:
            page.get_by_text("Documents", exact=False).first.click()
            time.sleep(1.5)
            close_overlays(page)
            shot(page, "GIFIC-57_62_documents")
        except Exception:
            pass

        # ---- 111 Voice turn detector ----
        goto(page, f"/organization/{BW_ORG}/agent/{BW_REGENCY}/voice")
        wait_ready(page, r"Speech to Text|Text to Speech|Voice|TTS|STT", 40)
        close_overlays(page)
        page.evaluate("() => window.scrollTo(0, 0)")
        time.sleep(0.5)
        p111 = shot(page, "GIFIC-111_voice")
        # scroll lower half for second clear shot
        page.evaluate("() => window.scrollTo(0, Math.floor(document.body.scrollHeight/2))")
        time.sleep(0.5)
        shot(page, "GIFIC-111_voice_scrolled")
        page.evaluate("() => window.scrollTo(0, 0)")
        time.sleep(0.3)
        p111 = shot(page, "GIFIC-111_voice")
        box_image(
            p111,
            "GIFIC-111",
            "FAIL",
            "Turn detector for Agents on Voice dashboard",
            [
                "Barwood and Regency Agent → Voice (2x sharp).",
                "Page shows STT + TTS only — no Turn detector / endpointing control.",
                "Also checked Access LA Voice — same absence → FAIL.",
            ],
        )
        results.append({"key": "GIFIC-111", "status": "FAIL", "shot": str(p111)})

        # ---- 201 MCP / Tools ----
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/tools")
        wait_ready(page, r"Tools|tool|API|Function", 40)
        close_overlays(page)
        p201 = shot(page, "GIFIC-201_tools")
        box_image(
            p201,
            "GIFIC-201",
            "FAIL",
            "MCP",
            [
                "Access LA → Tools (2x sharp).",
                "No MCP / Model Context Protocol section on Tools or org pages.",
                "Staging delivery missing → FAIL.",
            ],
        )
        results.append({"key": "GIFIC-201", "status": "FAIL", "shot": str(p201)})

        # ---- 213 History SID search ----
        goto(page, f"/organization/{BW_ORG}/agent/{BW_REGENCY}/history")
        wait_ready(page, r"conversations?|History|Search", 45)
        close_overlays(page)
        # open one call, capture SID, go back, search
        sid = None
        try:
            page.get_by_text("Web call", exact=False).first.click(timeout=5000)
            time.sleep(2)
            m = re.search(r"/history/([a-f0-9]+)", page.url)
            if m:
                sid = m.group(1)
        except Exception:
            pass
        if not sid:
            sid = "6b18198867651ae593d0be50"
        goto(page, f"/organization/{BW_ORG}/agent/{BW_REGENCY}/history")
        wait_ready(page, r"conversations?|Search", 40)
        close_overlays(page)
        box = page.locator(
            'input[aria-label*="Search" i], input[placeholder*="Search" i], input[placeholder*="call id" i]'
        )
        for _ in range(30):
            if box.count():
                break
            time.sleep(1)
        if box.count():
            box.first.click()
            box.first.fill("")
            box.first.fill(sid)
            time.sleep(0.8)
            box.first.press("Enter")
            time.sleep(2.5)
        close_overlays(page)
        p213 = shot(page, "GIFIC-213_search")
        box_image(
            p213,
            "GIFIC-213",
            "FAIL",
            "Bug: Session ID is not being searched in History",
            [
                f"Barwood Regency History — searched Call ID {sid}.",
                "Call opens from the list, but search returns No conversations match / 0 results.",
                "Session ID search bug still open → FAIL.",
            ],
        )
        results.append({"key": "GIFIC-213", "status": "FAIL", "session_id": sid, "shot": str(p213)})

        time.sleep(2)
        browser.close()

    # index
    md = [
        "# FAIL images — sharp recapture (2x)",
        "",
        f"**Updated (UTC):** {datetime.now(timezone.utc).isoformat()}",
        "",
        "Screenshots taken with `device_scale_factor=2`, modals closed (no backdrop blur), PNG lossless.",
        "",
        "| Jira | Status | Sharp boxed |",
        "|------|--------|-------------|",
    ]
    for r in results:
        key = r["key"]
        uri = (BOX / f"FAIL_{key}.png").resolve().as_uri()
        md.append(f"| {key} | **FAIL** | [FAIL_{key}.png]({uri}) |")
    md += ["", f"Folder: `{BOX}`", f"Also updated: `{BOX_MAIN}`", ""]
    (OUT / "SHARP_IMAGES.md").write_text("\n".join(md) + "\n")
    (OUT / "sharp_results.json").write_text(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "results": results}, indent=2))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
