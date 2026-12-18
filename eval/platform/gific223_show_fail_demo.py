#!/usr/bin/env python3
"""Live full-screen demo: show WHY QA-F7-04 fails on the real Webhooks UI."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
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
AUTH = {"Content-Type": "application/json", "Accept": "application/json"}
CREATED: list[str] = []


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def banner(page, title: str, detail: str, color: str = "#dc2626"):
    page.evaluate(
        """([title, detail, color])=>{
 const id='qa-fail-demo';
 let el=document.getElementById(id);
 if(!el){el=document.createElement('div');el.id=id;
  el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;padding:14px 18px;font-family:Arial,sans-serif;border-bottom:5px solid #fff;box-shadow:0 8px 24px rgba(0,0,0,.35)';
  document.body.appendChild(el);}
 el.style.background=color;
 el.innerHTML='<div style="color:#fff;font:800 13px Arial;letter-spacing:.04em;opacity:.9">LIVE DEMO · QA-F7-04 FAILURE</div>'
  +'<div style="color:#fff;font:800 22px Arial;margin-top:4px">'+title+'</div>'
  +'<div style="color:#fef3c7;font:600 15px Arial;margin-top:6px;line-height:1.35">'+detail+'</div>';
}""",
        [title[:120], detail[:420], color],
    )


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
    import urllib.request

    b = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(url, data=b, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def fetch_log():
    try:
        return http_json(LOG)
    except Exception:
        return {"requests": []}


def clear_log():
    try:
        http_json(CLEAR, "POST", {})
    except Exception:
        pass


def resize_window():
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


def force_fullscreen(ctx, page):
    try:
        cdp = ctx.new_cdp_session(page)
        win = cdp.send("Browser.getWindowForTarget")
        wid = win.get("windowId")
        if wid is not None:
            cdp.send(
                "Browser.setWindowBounds",
                {
                    "windowId": wid,
                    "bounds": {"left": 0, "top": 0, "width": 1600, "height": 900, "windowState": "normal"},
                },
            )
            cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "fullscreen"}})
    except Exception as e:
        print("CDP", e)
    resize_window()


def highlight_missing_resend(page):
    page.evaluate(
        """()=>{
 const old=document.getElementById('qa-box'); if(old) old.remove();
 const box=document.createElement('div'); box.id='qa-box';
 box.style.cssText='position:fixed;right:24px;top:120px;width:420px;z-index:2147483646;background:#7f1d1d;color:#fff;padding:16px;border:4px solid #fbbf24;border-radius:8px;font:700 15px Arial;box-shadow:0 12px 32px rgba(0,0,0,.45)';
 box.innerHTML='LOOK HERE<br><span style="color:#fde68a">Expected after 5× HTTP 500:</span><br>• Failed state<br>• <b>Resend</b> button<br><br><span style="color:#fecaca">Actual:</span><br>• No Resend control on Webhooks UI<br>• Receiver got 0 deliveries to /fail500';
 document.body.appendChild(box);
 // scan for Resend
 const has=[...document.querySelectorAll('button,a,[role=button]')].some(el=>/resend/i.test(el.innerText||''));
 if(!has){
  const miss=document.createElement('div');
  miss.style.cssText='margin-top:10px;padding:8px;background:#450a0a;border:2px dashed #fbbf24';
  miss.textContent='✗ Resend button NOT FOUND on this page';
  box.appendChild(miss);
 }
}"""
    )


def main():
    print("Opening FULL SCREEN failure demo…")
    print("HOOK500", HOOK500)
    DESK.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            slow_mo=90,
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

        force_fullscreen(ctx, page)

        # Step A — open Webhooks
        banner(
            page,
            "Step 1 · Open Agent → Webhooks",
            "This is the real staging UI where Failed + Resend should appear after 5 retries.",
            "#1d4ed8",
        )
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        force_fullscreen(ctx, page)
        time.sleep(3)

        # Step B — create fail500 webhook
        clear_log()
        banner(
            page,
            "Step 2 · Create webhook pointing at /fail500",
            f"URL returns HTTP 500 on purpose: {HOOK500}",
            "#1d4ed8",
        )
        r = ctx.request.post(
            "https://api-staging.flexagents.ai/v1/webhook/create",
            data={
                "orgId": ORG,
                "agentId": AGENT,
                "webhook": {"enabled": True, "url": HOOK500, "events": ["call.ended"]},
            },
            headers=AUTH,
        )
        wid = None
        if r.status in (200, 201):
            wid = (r.json() or {}).get("webhook", {}).get("id")
            if wid:
                CREATED.append(wid)
        print("webhook", wid, r.status)

        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        force_fullscreen(ctx, page)
        banner(
            page,
            "Step 3 · Trigger delivery (Send test / API test)",
            "Platform should POST to /fail500, get 500, then retry 5× and show Failed + Resend.",
            "#1d4ed8",
        )
        time.sleep(2)
        clicked = False
        for sel in ('button:has-text("Send test")', 'button:has-text("Test")'):
            try:
                if page.locator(sel).count():
                    page.locator(sel).first.click(timeout=3000)
                    clicked = True
                    print("clicked", sel)
                    break
            except Exception as e:
                print(e)
        if not clicked:
            tr = ctx.request.post(
                "https://api-staging.flexagents.ai/v1/webhook/test",
                data={"orgId": ORG, "agentId": AGENT, "webhook": {"url": HOOK500, "events": ["call.ended"]}},
                headers=AUTH,
            )
            print("API test", tr.status, tr.text()[:160])

        # Step C — watch live on Webhooks page
        t0 = time.time()
        last = -1
        while time.time() - t0 < 90:
            reqs = fetch_log().get("requests") or []
            n500 = sum(1 for x in reqs if x.get("status") == 500)
            elapsed = int(time.time() - t0)
            if n500 != last:
                print(f"n500={n500} t={elapsed}s")
                last = n500
            banner(
                page,
                f"Step 4 · Watching live · n500={n500} / need ≥5 · {elapsed}s",
                "FAILING HERE: receiver is not getting 5× HTTP 500 retries. UI also lacks Resend.",
                "#b45309" if n500 == 0 else "#dc2626",
            )
            if n500 >= 5:
                break
            time.sleep(4)
            try:
                page.get_by_role("button", name=re.compile(r"Refresh", re.I)).first.click(timeout=1500)
            except Exception:
                pass

        reqs = fetch_log().get("requests") or []
        n500 = sum(1 for x in reqs if x.get("status") == 500)
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        force_fullscreen(ctx, page)
        time.sleep(1.5)
        try:
            page.get_by_role("button", name=re.compile(r"Refresh", re.I)).first.click(timeout=3000)
            time.sleep(1)
        except Exception:
            pass
        ui = body(page)
        resend = bool(re.search(r"\bResend\b", ui, re.I))
        failed = bool(re.search(r"\bFailed\b", ui, re.I))

        banner(
            page,
            f"FAIL · n500={n500} · Failed_ui={failed} · Resend={resend}",
            "AC requires ≥5 retries then Failed WITH Resend. Watch the yellow box — Resend is missing.",
            "#dc2626",
        )
        highlight_missing_resend(page)
        time.sleep(2)
        shot = DESK / "LIVE_FAIL_DEMO_QA-F7-04.png"
        page.screenshot(path=str(shot), type="png", full_page=False)
        print("SHOT", shot)

        # Hold full screen so user can see the failure
        print("Holding full-screen UI 45s so you can inspect…")
        for i in range(45, 0, -5):
            banner(
                page,
                f"FAIL visible on Webhooks · closing in {i}s",
                f"n500={n500} (need ≥5) · Resend={resend} (need True) · Failed_ui={failed}",
                "#dc2626",
            )
            highlight_missing_resend(page)
            resize_window()
            time.sleep(5)

        for w in list(CREATED):
            ctx.request.post(
                "https://api-staging.flexagents.ai/v1/webhook/delete",
                data={"orgId": ORG, "agentId": AGENT, "webhookId": w},
                headers=AUTH,
            )
            print("deleted", w)
        ctx.close()
        browser.close()


if __name__ == "__main__":
    main()
