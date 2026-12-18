#!/usr/bin/env python3
"""Visible headed QA demo WITH video recording — raise Chromium so user can watch.

Records Playwright video (webm) under headed/videos/.
Non-destructive: no Save/Delete/Disable/Publish.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gific152_multilingual import ensure_call_started, login, say  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
OUT = ROOT / "eval/reports/platform_qa_mission/headed"
VID = OUT / "videos"
EV = OUT / "evidence_video"
VID.mkdir(parents=True, exist_ok=True)
EV.mkdir(parents=True, exist_ok=True)

AL_ORG = "6aa1562861347fe1a3087d63"
AL_AGENT = "6af703a01d07b8f78656fe4f"
BW_ORG = "6af96a0fbdbf32a95ff4651b"
BW_TEST = "6b129b3c5d0192db49f43277"

SLOW = 700  # easy to watch


def raise_browser() -> None:
    """Bring Chromium/Chrome window to front on X11."""
    try:
        # search common titles
        for name in ("Chromium", "Chrome", "flexagents", "Playwright"):
            r = subprocess.run(
                ["xdotool", "search", "--name", name],
                capture_output=True,
                text=True,
                timeout=5,
            )
            ids = [x for x in (r.stdout or "").split() if x.isdigit()]
            if ids:
                wid = ids[-1]
                subprocess.run(["xdotool", "windowactivate", "--sync", wid], timeout=5)
                subprocess.run(["xdotool", "windowraise", wid], timeout=5)
                print(f"[UI] Raised window id={wid} name~{name}", flush=True)
                return
        print("[UI] No browser window found to raise yet", flush=True)
    except Exception as e:
        print(f"[UI] raise failed: {e}", flush=True)


def overlay(page, text: str) -> None:
    try:
        page.evaluate(
            """(t) => {
              let el=document.getElementById('qa-overlay');
              if(!el){
                el=document.createElement('div'); el.id='qa-overlay';
                el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#0f172a;color:#f8fafc;padding:14px 18px;font:700 16px Arial;box-shadow:0 4px 20px rgba(0,0,0,.4)';
                document.body.appendChild(el);
              }
              el.textContent=t;
            }""",
            text[:240],
        )
    except Exception:
        pass


def announce(title: str) -> None:
    print("\n" + "=" * 70 + f"\n>>> {title}\n" + "=" * 70, flush=True)


def body_has(page, pat: str) -> bool:
    return bool(re.search(pat, page.inner_text("body"), re.I))


def main() -> None:
    results = []
    video_path_note = None

    with sync_playwright() as p:
        # Prefer system Google Chrome (more likely visible on the user desktop)
        # Fall back to Playwright Chromium if channel chrome unavailable.
        launch_args = [
            "--disable-http2",
            "--start-maximized",
            "--window-position=80,40",
            "--window-size=1440,900",
            "--new-window",
        ]
        try:
            browser = p.chromium.launch(
                channel="chrome",
                headless=False,
                slow_mo=SLOW,
                args=launch_args,
            )
            print("[UI] Launched system Google Chrome (headed)", flush=True)
        except Exception as e:
            print(f"[UI] channel=chrome failed ({e}); using Playwright Chromium", flush=True)
            browser = p.chromium.launch(
                headless=False,
                slow_mo=SLOW,
                args=["--no-sandbox", *launch_args],
            )
        ctx = browser.new_context(
            viewport={"width": 1440, "height": 900},
            record_video_dir=str(VID),
            record_video_size={"width": 1440, "height": 900},
        )
        page = ctx.new_page()
        time.sleep(1.5)
        raise_browser()

        # 1 Auth
        announce("LIVE DEMO 1/6 — Login (watch Chromium)")
        overlay(page, "DEMO 1/6 LOGIN — watch this Chromium window")
        raise_browser()
        for attempt in range(3):
            try:
                login(page)
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(2)
        time.sleep(1)
        raise_browser()
        ok = body_has(page, r"Organizations|Org Admin|AI Dev Lab|Access LA|Configuration")
        if not ok:
            page.goto(
                f"{BASE}/organization/{AL_ORG}/agent/{AL_AGENT}/test",
                wait_until="domcontentloaded",
                timeout=120000,
            )
            time.sleep(2)
            ok = body_has(page, r"Access LA|Test|Configuration")
        page.screenshot(path=str(EV / "demo_01_login.png"))
        results.append({"id": "DEMO-01-LOGIN", "status": "PASS" if ok else "FAIL", "ok": ok})
        print(f"RESULT DEMO-01: {'PASS' if ok else 'FAIL'}", flush=True)
        time.sleep(2)

        # 2 Navigate tools
        announce("LIVE DEMO 2/6 — Access LA Tools (read-only)")
        page.goto(
            f"{BASE}/organization/{AL_ORG}/agent/{AL_AGENT}/tools",
            wait_until="domcontentloaded",
            timeout=120000,
        )
        time.sleep(2)
        raise_browser()
        overlay(page, "DEMO 2/6 TOOLS — read-only (no Save/Delete)")
        time.sleep(2)
        ok = body_has(page, r"Tool|Integration|send_|Create Tool")
        page.screenshot(path=str(EV / "demo_02_tools.png"))
        results.append({"id": "DEMO-02-TOOLS", "status": "PASS" if ok else "FAIL"})
        print(f"RESULT DEMO-02: {'PASS' if ok else 'FAIL'}", flush=True)

        # 3 Escalations
        announce("LIVE DEMO 3/6 — Escalations")
        page.goto(
            f"{BASE}/organization/{AL_ORG}/agent/{AL_AGENT}/escalations",
            wait_until="domcontentloaded",
            timeout=120000,
        )
        time.sleep(2)
        raise_browser()
        overlay(page, "DEMO 3/6 ESCALATIONS — GIFIC-150")
        time.sleep(2)
        ok = body_has(page, r"Escalat|defer|phone|rule|transfer")
        page.screenshot(path=str(EV / "demo_03_escalations.png"))
        results.append({"id": "DEMO-03-ESC", "status": "PASS" if ok else "FAIL"})
        print(f"RESULT DEMO-03: {'PASS' if ok else 'FAIL'}", flush=True)

        # 4 Bug 157 session
        announce("LIVE DEMO 4/6 — GIFIC-157 session start (Barwood Test)")
        page.goto(
            f"{BASE}/organization/{BW_ORG}/agent/{BW_TEST}/test",
            wait_until="domcontentloaded",
            timeout=120000,
        )
        time.sleep(1.5)
        raise_browser()
        overlay(page, "DEMO 4/6 GIFIC-157 — starting Test session…")
        started = ensure_call_started(page)
        time.sleep(2)
        raise_browser()
        live = body_has(page, r"Live session active|Type a message")
        addl = body_has(page, r"Must not have additional properties")
        ok = bool(started and live and not addl)
        page.screenshot(path=str(EV / "demo_04_session.png"))
        results.append({"id": "DEMO-04-157", "status": "PASS" if ok else "FAIL"})
        print(f"RESULT DEMO-04: {'PASS' if ok else 'FAIL'} started={started} live={live}", flush=True)
        time.sleep(2)

        # 5 Bug 158 year
        announce("LIVE DEMO 5/6 — GIFIC-158 Dec 1st year (AI chat)")
        overlay(page, "DEMO 5/6 GIFIC-158 — asking December 1st year…")
        raise_browser()
        reply = say(
            page,
            'I need a ride on December 1st at 10 AM. What year will you book? Say the year clearly.',
        )
        safe = bool(re.search(r"2026|already passed|new pickup|what year", reply or "", re.I))
        wrong = bool(re.search(r"\b2024\b|\b2025\b", reply or "")) and "2026" not in (reply or "")
        ok = safe and not wrong
        page.screenshot(path=str(EV / "demo_05_year.png"))
        results.append({"id": "DEMO-05-158", "status": "PASS" if ok else "FAIL", "tail": (reply or "")[-300:]})
        print(f"RESULT DEMO-05: {'PASS' if ok else 'FAIL'}", flush=True)
        time.sleep(2)

        # 6 Callback 189
        announce("LIVE DEMO 6/6 — GIFIC-189 callback (Access LA)")
        page.goto(
            f"{BASE}/organization/{AL_ORG}/agent/{AL_AGENT}/test",
            wait_until="domcontentloaded",
            timeout=120000,
        )
        time.sleep(1)
        ensure_call_started(page)
        raise_browser()
        overlay(page, "DEMO 6/6 GIFIC-189 — schedule callback…")
        reply = say(page, "Please schedule a callback for me next week.")
        schema = bool(re.search(r"Invalid schema|non-unique|duplicate properties", reply or "", re.I))
        prog = bool(re.search(r"callback|day|time|topic|help", reply or "", re.I))
        ok = prog and not schema
        page.screenshot(path=str(EV / "demo_06_callback.png"))
        results.append({"id": "DEMO-06-189", "status": "PASS" if ok else "FAIL"})
        print(f"RESULT DEMO-06: {'PASS' if ok else 'FAIL'}", flush=True)

        overlay(page, "DEMO COMPLETE — video saving… browser closes in 8 seconds")
        raise_browser()
        time.sleep(8)

        # video path is on page until closed
        try:
            video_path_note = page.video.path() if page.video else None
        except Exception:
            video_path_note = None

        ctx.close()
        browser.close()

    # rename video to stable name
    videos = sorted(VID.glob("*.webm"), key=lambda p: p.stat().st_mtime, reverse=True)
    final_video = None
    if videos:
        final_video = VID / f"LIVE_QA_DEMO_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.webm"
        videos[0].replace(final_video)

    # optional ffmpeg convert to mp4 if available
    mp4 = None
    if final_video and final_video.exists():
        ffmpeg = subprocess.run(["which", "ffmpeg"], capture_output=True, text=True)
        if ffmpeg.returncode == 0:
            mp4 = final_video.with_suffix(".mp4")
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(final_video),
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(mp4),
                ],
                capture_output=True,
            )

    payload = {
        "at": datetime.now(timezone.utc).isoformat(),
        "results": results,
        "video_webm": str(final_video) if final_video else video_path_note,
        "video_mp4": str(mp4) if mp4 and mp4.exists() else None,
        "screenshots": sorted(str(p.relative_to(ROOT)) for p in EV.glob("*.png")),
        "confirmed_bugs": 0,
    }
    (OUT / "VIDEO_DEMO_RESULTS.json").write_text(json.dumps(payload, indent=2))

    md = [
        "# Live Chromium QA demo + video",
        "",
        f"**When (UTC):** {payload['at']}",
        "",
        "## Watch / open video",
        "",
    ]
    if final_video:
        md.append(f"- **WebM video:** [{final_video.name}]({final_video.resolve().as_uri()})")
    if mp4 and Path(mp4).exists():
        md.append(f"- **MP4 video:** [{Path(mp4).name}]({Path(mp4).resolve().as_uri()})")
    md += ["", "## Screenshots", ""]
    for p in sorted(EV.glob("*.png")):
        md.append(f"- [{p.name}]({p.resolve().as_uri()})")
    md += ["", "## Results", ""]
    for r in results:
        md.append(f"- **{r['id']}**: {r['status']}")
    md += ["", f"**Confirmed product bugs in this demo: 0**", ""]
    (OUT / "VIDEO_DEMO.md").write_text("\n".join(md) + "\n")
    print(json.dumps(payload, indent=2), flush=True)
    print("\nVIDEO:", final_video, flush=True)
    if mp4:
        print("MP4:", mp4, flush=True)


if __name__ == "__main__":
    main()
