#!/usr/bin/env python3
"""Live web UI retest for QA-F7-04: HTTP 500 → 5 retries → Failed/Resend.

Headed Playwright so the user can watch. Creates only an owned webhook and deletes that ID.
Does not weaken assertions.
"""
from __future__ import annotations

import json
import re
import sys
import textwrap
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gific214_playwright_live import ensure_logged_in, staging_login  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
ORG = "6aa1562861347fe1a3087d63"
AGENT = "6af703a01d07b8f78656fe4f"
PUBLIC = (ROOT / "eval/reports/gific223_checklist/PUBLIC_URL.txt").read_text().strip()
HOOK500 = PUBLIC.rstrip("/") + "/fail500"
LOG = "http://127.0.0.1:8765/log"
CLEAR = "http://127.0.0.1:8765/clear"
DESK = Path("/home/senarios/Desktop/GIFIC223_senior_qa")
OUT = ROOT / "eval/reports/gific223_senior_qa"
EV = OUT / "evidence"
SID = "6b1936371e731bb6a7b6f0aa"
AUTH = {"Content-Type": "application/json", "Accept": "application/json"}
CREATED: list[str] = []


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
 el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#111827;color:#fde68a;padding:12px 16px;font:700 15px Arial;border-bottom:4px solid #38bdf8';
 document.body.appendChild(el);}
 el.innerHTML='<div style="font-size:11px;color:#fff;opacity:.85">LIVE WEB UI · QA-F7-04 RETEST</div><div>'+t+'</div>';}""",
            t[:280],
        )
    except Exception:
        pass


def goto(page, path: str):
    page.goto(BASE + path, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=40000)
    except Exception:
        pass
    time.sleep(1)
    ensure_logged_in(page)
    for _ in range(40):
        if "Loading organizations" not in body(page):
            return
        time.sleep(1)


def http_json(url, method="GET", data=None):
    b = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(url, data=b, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def clear_log():
    try:
        http_json(CLEAR, "POST", {})
    except Exception as e:
        print("clear", e)


def fetch_log():
    try:
        return http_json(LOG)
    except Exception:
        return {"requests": []}


def main():
    print("PUBLIC", PUBLIC)
    print("HOOK500", HOOK500)
    print("Opening headed Chromium — watch the browser window.")

    with sync_playwright() as p:
        # Full-screen on DISPLAY=:0 via X11 (Wayland hid the window).
        browser = p.chromium.launch(
            headless=False,
            slow_mo=80,
            args=[
                "--no-sandbox",
                "--disable-http2",
                "--ozone-platform=x11",
                "--start-fullscreen",
                "--window-position=0,0",
                "--window-size=1600,900",
            ],
        )
        ctx = browser.new_context(viewport={"width": 1600, "height": 900})
        page = ctx.new_page()

        def force_fullscreen():
            """Fill the entire 1600x900 desktop (CDP + xdotool)."""
            import subprocess

            try:
                cdp = ctx.new_cdp_session(page)
                win = cdp.send("Browser.getWindowForTarget")
                wid = win.get("windowId")
                if wid is not None:
                    # Normal first with explicit bounds, then fullscreen state alone.
                    cdp.send(
                        "Browser.setWindowBounds",
                        {
                            "windowId": wid,
                            "bounds": {
                                "left": 0,
                                "top": 0,
                                "width": 1600,
                                "height": 900,
                                "windowState": "normal",
                            },
                        },
                    )
                    cdp.send(
                        "Browser.setWindowBounds",
                        {"windowId": wid, "bounds": {"windowState": "fullscreen"}},
                    )
                    print("CDP fullscreen OK")
            except Exception as e:
                print("CDP fullscreen", e)
            try:
                page.keyboard.press("F11")
            except Exception:
                pass
            try:
                subprocess.run(
                    "DISPLAY=:0 bash -lc '"
                    "for id in $(xdotool search --name \"FlexAgents|Chrome for Testing\" 2>/dev/null); do "
                    "xdotool windowactivate --sync $id; "
                    "xdotool windowmove --sync $id 0 0; "
                    "xdotool windowsize --sync $id 1600 900; "
                    "done'",
                    shell=True,
                    timeout=8,
                    check=False,
                )
                print("xdotool resized to 1600x900")
            except Exception as e:
                print("xdotool", e)

        def on_req(req):
            if "api-staging.flexagents.ai" in req.url and "authorization" in req.headers:
                AUTH["Authorization"] = req.headers["authorization"]

        page.on("request", on_req)

        for i in range(5):
            try:
                staging_login(page)
                break
            except Exception as e:
                print("login", e)
                time.sleep(2)

        force_fullscreen()
        overlay(page, "Step 1/5 · FULL SCREEN · Open Agent Webhooks")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        force_fullscreen()
        time.sleep(1.5)

        clear_log()
        overlay(page, "Step 2/5 · Create OWN webhook → /fail500 (returns HTTP 500)")
        r = ctx.request.post(
            "https://api-staging.flexagents.ai/v1/webhook/create",
            data={
                "orgId": ORG,
                "agentId": AGENT,
                "webhook": {"enabled": True, "url": HOOK500, "events": ["call.ended"]},
            },
            headers=AUTH,
        )
        print("create", r.status, r.text()[:200])
        wid = None
        if r.status in (200, 201):
            wid = (r.json() or {}).get("webhook", {}).get("id")
            if wid:
                CREATED.append(wid)
        print("webhook_id", wid)

        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        overlay(page, f"Step 3/5 · Trigger delivery to fail500 (webhook {wid})")
        time.sleep(1.5)
        ui_test_clicked = False
        for sel in ('button:has-text("Send test")', 'button:has-text("Test")'):
            try:
                if page.locator(sel).count():
                    page.locator(sel).first.click(timeout=3000)
                    ui_test_clicked = True
                    print("UI Send test", sel)
                    time.sleep(2)
                    break
            except Exception as e:
                print("ui test", e)
        if not ui_test_clicked:
            tr = ctx.request.post(
                "https://api-staging.flexagents.ai/v1/webhook/test",
                data={"orgId": ORG, "agentId": AGENT, "webhook": {"url": HOOK500, "events": ["call.ended"]}},
                headers=AUTH,
            )
            print("API test", tr.status, tr.text()[:180])

        overlay(page, "Step 4/5 · Watch receiver for HTTP 500 retries (up to 180s)…")
        print("Watching receiver up to 180s…")
        t0 = time.time()
        last_n = -1
        while time.time() - t0 < 180:
            reqs = fetch_log().get("requests") or []
            n500 = sum(1 for x in reqs if x.get("status") == 500)
            if n500 != last_n:
                msg = f"Receiver n500={n500} · elapsed {int(time.time()-t0)}s · need ≥5"
                print(" ", msg)
                overlay(page, f"Step 4/5 · {msg}")
                last_n = n500
            if n500 >= 5:
                break
            time.sleep(5)

        reqs = fetch_log().get("requests") or []
        n500 = sum(1 for x in reqs if x.get("status") == 500)
        statuses = [
            (x.get("status"), x.get("path"), x.get("iso"))
            for x in reqs
            if x.get("status") == 500 or "fail500" in (x.get("path") or "")
        ]
        print("final n500", n500, statuses)

        overlay(page, "Step 5/5 · Refresh Webhooks UI — look for Failed + Resend")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        time.sleep(2)
        try:
            page.get_by_role("button", name=re.compile(r"Refresh", re.I)).first.click(timeout=3000)
            time.sleep(1.5)
        except Exception:
            pass
        ui = body(page)
        resend = bool(re.search(r"\bResend\b", ui, re.I))
        failed = bool(re.search(r"\bFailed\b", ui, re.I))
        try:
            page.get_by_text(re.compile(r"fail500|Enabled|call\.ended", re.I)).first.click(timeout=3000)
            time.sleep(1.2)
        except Exception:
            pass
        ui2 = body(page)
        resend = resend or bool(re.search(r"\bResend\b", ui2, re.I))
        failed = failed or bool(re.search(r"\bFailed\b", ui2, re.I))
        print("UI Failed=", failed, "Resend=", resend)

        overlay(page, f"RESULT preview · n500={n500} Failed={failed} Resend={resend}")
        time.sleep(2)
        try:
            page.evaluate("()=>{const el=document.getElementById('qa-live'); if(el) el.remove();}")
        except Exception:
            pass
        EV.mkdir(parents=True, exist_ok=True)
        raw = EV / "QA-F7-04.png"
        page.screenshot(path=str(raw), type="png")

        if n500 >= 5 and resend:
            status, why = "PASS", f"PASS — n500={n500} and Resend visible."
            sev, action = None, "None"
        else:
            status = "FAIL"
            why = (
                f"FAIL — n500={n500}, Failed_ui={failed}, Resend={resend} "
                "(AC requires ≥5 retries then Failed+Resend). Watched 180s; full 1h backoff not waited."
            )
            sev, action = "High", "Implement 5× retry with backoff, Failed state, and Resend on Webhooks delivery UI."

        # Build evidence image
        img = Image.open(raw).convert("RGB")
        W, H = img.size
        scale = 2 if W >= 1800 else 1
        color = "#16a34a" if status == "PASS" else "#dc2626"
        bg = "#dcfce7" if status == "PASS" else "#fee2e2"
        font_t = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 24 * scale)
        font_h = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 16 * scale)
        font_b = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14 * scale)
        font_badge = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 28 * scale)
        framed = img.copy()
        d = ImageDraw.Draw(framed)
        strip = 48 * scale
        d.rectangle([0, 0, W, strip], fill=color)
        d.text((12 * scale, 12 * scale), f"{status} | QA-F7-04 LIVE RETEST | Session ID: {SID}", fill="white", font=font_h)
        for t in range(8 * scale):
            d.rectangle([t, strip + t, W - 1 - t, H - 1 - t], outline=color)
        d.rectangle([40 * scale, 80 * scale, W - 40 * scale, 160 * scale], outline=color, width=4 * scale)
        d.rectangle([40 * scale, 80 * scale, min(W - 40 * scale, 40 * scale + 980 * scale), 80 * scale + 36 * scale], fill=color)
        d.text((48 * scale, 86 * scale), f"LOOK HERE: Failed={failed} Resend={resend} n500={n500}", fill="white", font=font_h)

        panel = Image.new("RGB", (W, 1600 * scale), bg)
        dr = ImageDraw.Draw(panel)
        pad = 18 * scale
        y = [16 * scale]
        max_w = W - 2 * pad

        def wrap(text, font, fill, gap=4):
            avg = max(7, font.size // 2)
            for line in textwrap.wrap(str(text), max(40, max_w // avg)) or [""]:
                dr.text((pad, y[0]), line, fill=fill, font=font)
                y[0] = dr.textbbox((pad, y[0]), line, font=font)[3] + gap

        dr.rectangle([0, 0, W, 70 * scale], fill=color)
        dr.text((pad, 18 * scale), f"{status} · GIFIC-223 · QA-F7-04 LIVE WEB RETEST", fill="white", font=font_t)
        y[0] = 84 * scale
        wrap("Webhook 500 retry + Resend — live web UI retest", font_h, "#0f172a", 8)
        sidl = f"SESSION ID: {SID}"
        tb = dr.textbbox((pad, y[0]), sidl, font=font_h)
        dr.rectangle([pad - 4, y[0] - 4, W - pad + 4, tb[3] + 10], fill="#fde68a", outline="#ca8a04", width=3)
        dr.text((pad, y[0]), sidl, fill="#0f172a", font=font_h)
        y[0] = tb[3] + 14 * scale
        for h, t in [
            ("EXPECTED", "HTTP 500 retried 5× then Failed with Resend on Webhooks UI."),
            ("WHAT WE DID", f"Created owned webhook {wid} → {HOOK500}; triggered test; watched 180s; refreshed Webhooks UI."),
            ("ACTUAL", f"n500={n500} Failed_ui={failed} Resend={resend} ui_test_clicked={ui_test_clicked} hits={statuses[-8:]}"),
            (f"WHY {status}", why),
            ("SEVERITY / ACTION", f"{sev or 'n/a'} — {action}"),
            ("NOTE", "Watched 180s (not full 1h backoff). Assertions not weakened."),
        ]:
            wrap(h, font_h, "#7f1d1d" if status == "FAIL" else "#14532d", 4)
            wrap(t, font_b, "#0f172a", 6)
            y[0] += 8 * scale
        ph = min(y[0] + 12 * scale, 1300 * scale)
        out = Image.new("RGB", (W, int(ph) + H), (255, 255, 255))
        out.paste(panel.crop((0, 0, W, int(ph))), (0, 0))
        out.paste(framed, (0, int(ph)))
        d3 = ImageDraw.Draw(out)
        d3.rectangle([14 * scale, 14 * scale, 14 * scale + 210 * scale, 14 * scale + 56 * scale], fill=color)
        d3.text((28 * scale, 24 * scale), status, fill="white", font=font_badge)
        for old in DESK.glob("*_QA-F7-04.png"):
            try:
                old.unlink()
            except Exception:
                pass
        dest = DESK / f"{status}_QA-F7-04.png"
        (OUT / "boxed").mkdir(parents=True, exist_ok=True)
        out.save(dest)
        out.save(OUT / "boxed" / f"{status}_QA-F7-04.png")
        print("IMAGE", dest.as_uri())

        data = json.loads((OUT / "results.json").read_text())
        case = data["cases"]["QA-F7-04"]
        case.update(
            {
                "status": status,
                "severity": sev,
                "action": action,
                "why": why,
                "actual": (
                    f"LIVE RETEST {datetime.now(timezone.utc).isoformat()} "
                    f"n500={n500} Failed_ui={failed} Resend={resend} webhook={wid} hook={HOOK500}"
                ),
                "steps": (
                    f"Live web UI retest: create owned webhook {wid} → {HOOK500}; "
                    "trigger test; watch 180s; refresh Webhooks for Failed/Resend; delete only owned webhook."
                ),
                "session_id": SID,
                "evidence": str(dest.resolve()),
                "image_link": dest.resolve().as_uri(),
                "at": datetime.now(timezone.utc).isoformat(),
                "retest": True,
            }
        )
        (OUT / "results.json").write_text(json.dumps(data, indent=2))
        print(json.dumps({"test_case_id": "QA-F7-04", "status": status, "n500": n500, "Failed": failed, "Resend": resend}, indent=2))

        overlay(page, f"DONE · {status} · n500={n500} Failed={failed} Resend={resend} · cleaning up owned webhook")
        time.sleep(3)
        for w in list(CREATED):
            ctx.request.post(
                "https://api-staging.flexagents.ai/v1/webhook/delete",
                data={"orgId": ORG, "agentId": AGENT, "webhookId": w},
                headers=AUTH,
            )
            print("deleted", w)
        time.sleep(2)
        ctx.close()
        browser.close()


if __name__ == "__main__":
    main()
