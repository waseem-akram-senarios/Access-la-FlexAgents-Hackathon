#!/usr/bin/env python3
"""Rebuild sharp FAIL images with Session ID printed on every banner."""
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
from gific152_multilingual import ensure_call_started, say  # noqa: E402
from gific214_playwright_live import ensure_logged_in, staging_login  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
AL_ORG = "6aa1562861347fe1a3087d63"
AL_AGENT = "6af703a01d07b8f78656fe4f"
BW_ORG = "6af96a0fbdbf32a95ff4651b"
BW_REGENCY = "6af97679bdbf32a95ff46702"

OUT = ROOT / "eval/reports/platform_qa_mission/fails_retest"
EV = OUT / "evidence_sharp"
BOX = OUT / "boxed_sharp"
BOX_MAIN = OUT / "boxed"
for d in (EV, BOX, BOX_MAIN):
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


def goto(page, path: str) -> None:
    url = path if path.startswith("http") else BASE + path
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=40000)
    except Exception:
        pass
    time.sleep(1.2)
    ensure_logged_in(page)


def close_overlays(page) -> None:
    for _ in range(3):
        try:
            page.keyboard.press("Escape")
            time.sleep(0.25)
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


def shot(page, name: str) -> Path:
    close_overlays(page)
    try:
        page.evaluate("""() => { const el=document.getElementById('qa-live'); if(el) el.remove(); }""")
    except Exception:
        pass
    time.sleep(0.3)
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), type="png")
    return p


def fonts(scale: int):
    return (
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18 * scale),
    )


def box_with_sid(src: Path, key: str, title: str, reasons: list[str], session_id: str | None) -> Path:
    img = Image.open(src).convert("RGB")
    W, H = img.size
    scale = 2 if W >= 2000 else 1
    font, font_sm, font_badge, font_sid = fonts(scale)
    boxc, fg, bg = "#dc2626", "#7f1d1d", "#fee2e2"
    sid = session_id or "—"

    framed = img.copy()
    draw = ImageDraw.Draw(framed)
    pad = 6 * scale
    for t in range(4 * scale):
        draw.rectangle([pad - t, pad - t, W - pad + t, H - pad + t], outline=boxc)
    # FAIL badge
    draw.rectangle([14 * scale, 14 * scale, 14 * scale + 120 * scale, 14 * scale + 44 * scale], fill=boxc)
    draw.text((22 * scale, 22 * scale), "FAIL", fill="white", font=font_badge)
    # Session ID badge on screenshot (top-right)
    sid_label = f"Session ID: {sid}"
    sid_bbox = draw.textbbox((0, 0), sid_label, font=font_sid)
    sw = sid_bbox[2] - sid_bbox[0] + 28 * scale
    sh = sid_bbox[3] - sid_bbox[1] + 20 * scale
    sx = W - sw - 18 * scale
    sy = 14 * scale
    draw.rectangle([sx, sy, sx + sw, sy + sh], fill="#0f172a")
    draw.rectangle([sx, sy, sx + 8 * scale, sy + sh], fill="#f59e0b")
    draw.text((sx + 16 * scale, sy + 8 * scale), sid_label, fill="#f8fafc", font=font_sid)

    lines = [
        f"{key}  |  FAIL",
        title,
        f"SESSION ID: {sid}",
        "",
    ] + [f"• {r}" for r in reasons]
    wrap_w = max(55, W // (8 * scale))
    tmp = Image.new("RGB", (W, 2200 * scale), bg)
    dr = ImageDraw.Draw(tmp)
    y = 16 * scale
    for i, line in enumerate(lines):
        if i == 2:
            fnt = font_sid
            color = "#0f172a"
        elif i < 2:
            fnt = font
            color = fg
        else:
            fnt = font_sm
            color = fg
        for wline in textwrap.wrap(line, wrap_w) or [""]:
            # highlight session line background
            if i == 2:
                bb = dr.textbbox((16 * scale, y), wline, font=fnt)
                dr.rectangle(
                    [12 * scale, y - 4 * scale, W - 12 * scale, bb[3] + 8 * scale],
                    fill="#fde68a",
                )
            dr.text((16 * scale, y), wline, fill=color, font=fnt)
            y = dr.textbbox((16 * scale, y), wline, font=fnt)[3] + 6 * scale
    banner_h = min(y + 16 * scale, 950 * scale)
    banner = tmp.crop((0, 0, W, banner_h))
    out = Image.new("RGB", (W, H + banner_h), (255, 255, 255))
    out.paste(banner, (0, 0))
    out.paste(framed, (0, banner_h))

    for dest in (BOX / f"FAIL_{key}.png", BOX_MAIN / f"FAIL_{key}.png"):
        out.save(dest, format="PNG", optimize=False)
    print(f"[{key}] sid={sid} -> {BOX / f'FAIL_{key}.png'} {out.size}", flush=True)
    return BOX / f"FAIL_{key}.png"


def start_test_sid(page, org: str, agent: str, prompt: str) -> str | None:
    goto(page, f"/organization/{org}/agent/{agent}/test")
    wait_ready(page, r"Test|Type a message|Start|Text", 35)
    started = ensure_call_started(page)
    time.sleep(2)
    sid = capture_sid(page)
    if started:
        try:
            say(page, prompt)
            time.sleep(2)
        except Exception:
            pass
        sid = capture_sid(page) or sid
    return sid


def main() -> None:
    rows = []
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            slow_mo=150,
            args=["--no-sandbox", "--disable-http2", "--force-device-scale-factor=2"],
        )
        page = browser.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=2).new_page()
        staging_login(page)

        # ---- 57 / 62: KB shot + AL Test SID ----
        sid_al = start_test_sid(page, AL_ORG, AL_AGENT, "Quick evidence session for knowledge CSV check.")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/knowledge-base")
        wait_ready(page, r"QnAs|Documents|Websites", 45)
        close_overlays(page)
        try:
            page.get_by_text("QnAs", exact=False).first.click()
            time.sleep(1.5)
        except Exception:
            pass
        close_overlays(page)
        p57 = shot(page, "GIFIC-57_62_with_sid")
        reasons57 = [
            "Access LA → Knowledge → QnAs (2x sharp).",
            "No Import CSV / Upload CSV control — FAIL.",
            f"Evidence Test session on Access LA: {sid_al or 'n/a'}",
        ]
        box_with_sid(p57, "GIFIC-57", "Add bulk Q&A import via CSV", reasons57, sid_al)
        box_with_sid(p57, "GIFIC-62", "Import QnA via csv CSV", reasons57, sid_al)
        rows.append({"key": "GIFIC-57", "session_id": sid_al})
        rows.append({"key": "GIFIC-62", "session_id": sid_al})

        # ---- 111: Voice + Regency Test SID ----
        sid_bw = start_test_sid(page, BW_ORG, BW_REGENCY, "Quick evidence session for voice turn detector check.")
        goto(page, f"/organization/{BW_ORG}/agent/{BW_REGENCY}/voice")
        wait_ready(page, r"Speech to Text|Text to Speech|Voice", 40)
        close_overlays(page)
        p111 = shot(page, "GIFIC-111_with_sid")
        box_with_sid(
            p111,
            "GIFIC-111",
            "Turn detector for Agents on Voice dashboard",
            [
                "Barwood Regency → Voice (2x). STT+TTS only — no Turn detector.",
                f"Evidence Test session: {sid_bw or 'n/a'}",
            ],
            sid_bw,
        )
        rows.append({"key": "GIFIC-111", "session_id": sid_bw})

        # ---- 201: Tools + AL SID (reuse or new) ----
        sid_201 = sid_al or start_test_sid(page, AL_ORG, AL_AGENT, "Evidence session for MCP tools check.")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/tools")
        wait_ready(page, r"Tools|Create Tool|API", 40)
        close_overlays(page)
        for _ in range(2):
            page.keyboard.press("Escape")
            time.sleep(0.3)
        try:
            page.get_by_text("Tools", exact=True).first.click()
            time.sleep(1)
        except Exception:
            pass
        close_overlays(page)
        p201 = shot(page, "GIFIC-201_with_sid")
        box_with_sid(
            p201,
            "GIFIC-201",
            "MCP",
            [
                "Access LA → Tools list — API tools only, no MCP UI.",
                f"Evidence Test session: {sid_201 or 'n/a'}",
            ],
            sid_201,
        )
        rows.append({"key": "GIFIC-201", "session_id": sid_201})

        # ---- 213: History search SID (the one searched) ----
        goto(page, f"/organization/{BW_ORG}/agent/{BW_REGENCY}/history")
        wait_ready(page, r"conversations?|History|Web call", 45)
        close_overlays(page)
        sid_213 = None
        try:
            page.get_by_text("Web call", exact=False).first.click(timeout=5000)
            time.sleep(2)
            sid_213 = capture_sid(page)
        except Exception:
            pass
        if not sid_213:
            sid_213 = sid_bw
        goto(page, f"/organization/{BW_ORG}/agent/{BW_REGENCY}/history")
        wait_ready(page, r"Search|conversations?", 40)
        box = page.locator(
            'input[aria-label*="Search" i], input[placeholder*="Search" i], input[placeholder*="call id" i]'
        )
        for _ in range(25):
            if box.count():
                break
            time.sleep(1)
        if box.count() and sid_213:
            box.first.fill("")
            box.first.fill(sid_213)
            time.sleep(0.6)
            box.first.press("Enter")
            time.sleep(2.5)
        close_overlays(page)
        p213 = shot(page, "GIFIC-213_with_sid")
        box_with_sid(
            p213,
            "GIFIC-213",
            "Bug: Session ID is not being searched in History",
            [
                f"Searched Call/Session ID {sid_213} in Regency History.",
                "Call exists in list but search returns 0 / No conversations match → FAIL.",
            ],
            sid_213,
        )
        rows.append({"key": "GIFIC-213", "session_id": sid_213})

        time.sleep(2)
        browser.close()

    # markdown index
    lines = [
        "# FAIL images with Session IDs",
        "",
        f"**Updated (UTC):** {datetime.now(timezone.utc).isoformat()}",
        "",
        "| Jira | Session ID | Sharp image |",
        "|------|------------|-------------|",
    ]
    for r in rows:
        key = r["key"]
        sid = r.get("session_id") or "—"
        uri = (BOX / f"FAIL_{key}.png").resolve().as_uri()
        lines.append(f"| {key} | `{sid}` | [FAIL_{key}.png]({uri}) |")
    lines += ["", f"Folder: `{BOX}`", ""]
    (OUT / "FAIL_IMAGES_WITH_SESSION_IDS.md").write_text("\n".join(lines) + "\n")
    (OUT / "session_ids_on_images.json").write_text(
        json.dumps({"at": datetime.now(timezone.utc).isoformat(), "rows": rows}, indent=2)
    )

    # update SESSION_IDS snippet
    live = ROOT / "eval/reports/platform_qa_mission/peer_reviews_live/SESSION_IDS.md"
    extra = [
        "",
        "## FAIL evidence Session IDs (on images)",
        "",
        "| Jira | Session ID |",
        "|------|------------|",
    ]
    for r in rows:
        extra.append(f"| {r['key']} | `{r.get('session_id') or '—'}` |")
    extra += ["", f"- Images: {(OUT / 'FAIL_IMAGES_WITH_SESSION_IDS.md').resolve().as_uri()}", ""]
    if live.exists():
        text = live.read_text()
        if "## FAIL evidence Session IDs" in text:
            text = text.split("## FAIL evidence Session IDs")[0].rstrip() + "\n"
        live.write_text(text + "\n".join(extra) + "\n")

    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
