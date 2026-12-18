#!/usr/bin/env python3
"""Live demo: actual Test Agent call → webhook.site (HTTP 500) → watch retries.

Headed Chromium so you can watch. Deletes only the webhook created in this run.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gific152_multilingual import ensure_call_started, say  # noqa: E402
from gific214_playwright_live import ensure_logged_in, staging_login  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
ORG = "6aa1562861347fe1a3087d63"
AGENT = "6af703a01d07b8f78656fe4f"
TOKEN = "0727a3c1-17d6-4752-a24f-d367caae6409"
HOOK = f"https://webhook.site/{TOKEN}"
VIEW = f"https://webhook.site/#!/view/{TOKEN}"
AUTH = {"Content-Type": "application/json", "Accept": "application/json"}
OUT = Path("/home/senarios/Desktop/GIFIC223_senior_qa")
WATCH_S = 390  # 6.5 min for 5-min retry claim
CREATED: list[str] = []
SID = "—"


def http_json(method: str, url: str, data=None):
    b = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(
        url,
        data=b,
        method=method,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.status, json.load(r)


def force_500():
    http_json(
        "PUT",
        f"https://webhook.site/token/{TOKEN}",
        {
            "default_status": 500,
            "default_content": json.dumps({"error": "DOWN live-call retry demo"}),
            "default_content_type": "application/json",
        },
    )


def list_fa():
    _, data = http_json("GET", f"https://webhook.site/token/{TOKEN}/requests?sorting=oldest&per_page=100")
    out = []
    for x in data.get("data") or []:
        ua = x.get("user_agent") or ""
        if "FlexAgents" not in ua:
            continue
        content = x.get("content") or ""
        is_test = bool(re.search(r'"test"\s*:\s*true', content, re.I))
        ev = None
        m = re.search(r'"event"\s*:\s*"([^"]+)"', content)
        if m:
            ev = m.group(1)
        out.append(
            {
                "uuid": x.get("uuid"),
                "created_at": x.get("created_at"),
                "test": is_test,
                "event": ev,
                "snip": content[:160],
                "view": f"https://webhook.site/#!/view/{TOKEN}/{x.get('uuid')}/1",
            }
        )
    return out


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def banner(page, title: str, detail: str, color: str = "#1d4ed8"):
    try:
        page.evaluate(
            """([title, detail, color])=>{
 let el=document.getElementById('qa-live-call');
 if(!el){el=document.createElement('div');el.id='qa-live-call';
  el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;padding:12px 16px;font-family:Arial,sans-serif;border-bottom:4px solid #fbbf24;box-shadow:0 8px 24px rgba(0,0,0,.4)';
  document.body.appendChild(el);}
 el.style.background=color;
 el.innerHTML='<div style="color:#fff;font:800 12px Arial;opacity:.9">LIVE CALL DEMO · WEBHOOK RETRY</div>'
  +'<div style="color:#fff;font:800 20px Arial;margin-top:4px">'+title+'</div>'
  +'<div style="color:#fef3c7;font:600 14px Arial;margin-top:6px">'+detail+'</div>';
}""",
            [title[:140], detail[:420], color],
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


def end_call(page) -> bool:
    for sel in ("button:has-text('End call')", "button:has-text('Hang up')", "button:has-text('End')"):
        try:
            if page.locator(sel).count():
                page.locator(sel).first.click(timeout=2500)
                time.sleep(1.5)
                return True
        except Exception:
            pass
    return False


def capture_sid(page) -> str:
    global SID
    m = re.search(r"\bCall\s+([0-9a-f]{16,})\b", body(page), re.I)
    if m:
        SID = m.group(1)
    m2 = re.search(r"/history/([a-f0-9]{16,})", page.url)
    if m2:
        SID = m2.group(1)
    return SID


def resize_fs():
    try:
        subprocess.run(
            "DISPLAY=:0 bash -lc '"
            "xdotool key Escape Escape;"
            "for id in $(xdotool search --name \"Chrome for Testing|FlexAgents\" 2>/dev/null); do "
            "xdotool windowactivate --sync $id; xdotool windowmove $id 0 0; xdotool windowsize $id 1600 900; "
            "done'",
            shell=True,
            timeout=10,
            check=False,
        )
    except Exception:
        pass


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    print("HOOK", HOOK)
    print("VIEW", VIEW)
    force_500()
    print("Forced webhook.site → HTTP 500 (DOWN)")

    before = {h["uuid"] for h in list_fa()}
    print("FlexAgents hits before:", len(before))

    with sync_playwright() as p:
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
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
            ],
        )
        ctx = browser.new_context(
            viewport={"width": 1600, "height": 900},
            permissions=["microphone", "camera"],
        )
        page = ctx.new_page()

        def on_req(req):
            if "api-staging.flexagents.ai" in req.url and "authorization" in req.headers:
                AUTH["Authorization"] = req.headers["authorization"]

        page.on("request", on_req)

        for _ in range(5):
            try:
                staging_login(page)
                break
            except Exception as e:
                print("login", e)
                time.sleep(2)

        resize_fs()
        banner(page, "Step 1 · Create webhook → DOWN URL (500)", HOOK, "#1d4ed8")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        resize_fs()
        time.sleep(2)

        r = ctx.request.post(
            "https://api-staging.flexagents.ai/v1/webhook/create",
            data={
                "orgId": ORG,
                "agentId": AGENT,
                "webhook": {"enabled": True, "url": HOOK, "events": ["call.ended", "call.analyzed"]},
            },
            headers=AUTH,
        )
        wid = None
        if r.status in (200, 201):
            wid = (r.json() or {}).get("webhook", {}).get("id")
            if wid:
                CREATED.append(wid)
        print("webhook", wid, r.status)
        banner(page, f"Step 2 · Webhook created {wid}", "Opening Test Agent for REAL call…", "#1d4ed8")
        time.sleep(2)

        goto(page, f"/organization/{ORG}/agent/{AGENT}/test")
        resize_fs()
        banner(page, "Step 3 · Start real Test Agent call", "Watch Start Session → talk → End call", "#1d4ed8")
        time.sleep(1.5)
        started = ensure_call_started(page)
        print("started", started)
        time.sleep(2)
        capture_sid(page)
        if started:
            banner(page, f"Step 4 · In call · SID {SID}", "Sending marker text then hang up…", "#047857")
            try:
                say(page, f"QA live call retry marker {datetime.now(timezone.utc).strftime('%H%M%S')}")
            except Exception as e:
                print("say", e)
            time.sleep(4)
            capture_sid(page)

        banner(page, f"Step 5 · End call · SID {SID}", "t0 = hang-up — then watch webhook.site for retries", "#b45309")
        t_hang = time.time()
        ended = end_call(page) if started else False
        print("ended", ended, "SID", SID)
        page.screenshot(path=str(OUT / "LIVE_CALL_RETRY_AFTER_HANGUP.png"), type="png")

        # Stay on page / refresh webhooks while polling webhook.site
        timeline = []
        seen = set(before)
        last_bucket = -1
        while time.time() - t_hang < WATCH_S:
            for h in list_fa():
                if h["uuid"] in seen:
                    continue
                seen.add(h["uuid"])
                entry = {
                    "attempt": len(timeline) + 1,
                    "elapsed_s": round(time.time() - t_hang, 1),
                    "elapsed_min": round((time.time() - t_hang) / 60, 2),
                    "created_at": h["created_at"],
                    "test": h["test"],
                    "event": h["event"],
                    "view": h["view"],
                    "snip": h["snip"],
                }
                timeline.append(entry)
                print("HIT", entry)
            live_n = sum(1 for x in timeline if not x["test"])
            test_n = sum(1 for x in timeline if x["test"])
            elapsed = int(time.time() - t_hang)
            color = "#dc2626" if live_n == 0 else "#b45309"
            if live_n >= 2:
                color = "#047857"
            banner(
                page,
                f"Watching after hang-up · {elapsed}s · live_hits={live_n} test_hits={test_n}",
                f"Need: live call.ended then retries (~5 min). Dashboard: webhook.site view. SID={SID}",
                color,
            )
            if elapsed // 30 != last_bucket:
                last_bucket = elapsed // 30
                print(f"  … {elapsed}s live={live_n} test={test_n}")
            # periodically show webhooks page
            if elapsed in (60, 180, 300):
                try:
                    goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
                    resize_fs()
                except Exception:
                    pass
            if live_n >= 5:
                break
            time.sleep(8)

        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        resize_fs()
        time.sleep(1.5)
        ui = body(page)
        resend = bool(re.search(r"\bResend\b", ui, re.I))
        failed = bool(re.search(r"\bFailed\b", ui, re.I))
        live_n = sum(1 for x in timeline if not x["test"])
        test_n = sum(1 for x in timeline if x["test"])

        if live_n == 0:
            verdict = "FAIL — no LIVE call.ended on webhook.site after real hang-up (delivery missing)."
        elif live_n == 1:
            verdict = "FAIL — 1 live delivery (500) but NO retry in 6.5 min. Dev 5-min retry claim not observed."
        elif live_n >= 2:
            verdict = f"PARTIAL/PASS timing — {live_n} live hits. Check gaps ~5 min. Resend={resend}."
        else:
            verdict = "UNKNOWN"

        banner(page, f"DONE · {verdict[:80]}", f"live={live_n} test={test_n} Failed_ui={failed} Resend={resend} SID={SID}", "#dc2626" if "FAIL" in verdict else "#047857")
        page.screenshot(path=str(OUT / "LIVE_CALL_RETRY_FINAL.png"), type="png")
        time.sleep(12)

        for w in list(CREATED):
            ctx.request.post(
                "https://api-staging.flexagents.ai/v1/webhook/delete",
                data={"orgId": ORG, "agentId": AGENT, "webhookId": w},
                headers=AUTH,
            )
            print("deleted", w)
        ctx.close()
        browser.close()

    report = {
        "demo": "actual Test Agent call → webhook.site 500 → watch retries",
        "hook": HOOK,
        "view": VIEW,
        "session_id": SID,
        "webhook_id": wid,
        "started": started,
        "ended": ended,
        "watch_seconds": WATCH_S,
        "timeline": timeline,
        "live_hits": live_n,
        "test_hits": test_n,
        "ui": {"Failed": failed, "Resend": resend},
        "verdict": verdict,
        "at": datetime.now(timezone.utc).isoformat(),
        "note": "No LiveKit worker started by this script — uses dashboard Test Agent only.",
    }
    (OUT / "LIVE_CALL_RETRY_DEMO.json").write_text(json.dumps(report, indent=2))
    (OUT / "LIVE_CALL_RETRY_DEMO.txt").write_text(
        f"LIVE CALL WEBHOOK RETRY DEMO\n"
        f"Hook: {HOOK}\nView: {VIEW}\nSID: {SID}\n"
        f"Started={started} Ended={ended}\n"
        f"Live hits={live_n} Test hits={test_n}\n"
        f"Timeline: {json.dumps(timeline, indent=2)}\n"
        f"UI Failed={failed} Resend={resend}\n"
        f"VERDICT: {verdict}\n"
    )
    print(json.dumps(report, indent=2))
    print("WROTE", OUT / "LIVE_CALL_RETRY_DEMO.txt")


if __name__ == "__main__":
    main()
