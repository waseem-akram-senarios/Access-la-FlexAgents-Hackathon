#!/usr/bin/env python3
"""Continue F7 testing: Post-call tags × webhooks (live call + payload).

- Inspect tag types in UI (Text / Number / Date / legacy)
- Create OWN webhook → webhook.site (200) for call.ended + call.analyzed
- Run real Test Agent call, hang up
- Check History Tags tab + webhook.site payloads for tag fields
- Delete only the webhook created in this run
"""
from __future__ import annotations

import json
import re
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
AUTH = {"Content-Type": "application/json", "Accept": "application/json"}
OUT = Path("/home/senarios/Desktop/GIFIC223_senior_qa")
URLS = json.loads((OUT / "TAGS_WEBHOOK_URLS.json").read_text())
HOOK = URLS["url"]
VIEW = URLS["view"]
TOKEN = URLS["id"]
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


def list_fa():
    _, data = http_json("GET", f"https://webhook.site/token/{TOKEN}/requests?sorting=oldest&per_page=100")
    out = []
    for x in data.get("data") or []:
        ua = x.get("user_agent") or ""
        if "FlexAgents" not in ua:
            continue
        content = x.get("content") or ""
        try:
            payload = json.loads(content)
        except Exception:
            payload = {"raw": content}
        is_test = bool(payload.get("test")) if isinstance(payload, dict) else bool(
            re.search(r'"test"\s*:\s*true', content, re.I)
        )
        ev = payload.get("event") if isinstance(payload, dict) else None
        out.append(
            {
                "uuid": x.get("uuid"),
                "created_at": x.get("created_at"),
                "test": is_test,
                "event": ev,
                "payload": payload,
                "content": content,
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
 let el=document.getElementById('qa-tags-wh');
 if(!el){el=document.createElement('div');el.id='qa-tags-wh';
  el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;padding:12px 16px;font-family:Arial;border-bottom:4px solid #fbbf24';
  document.body.appendChild(el);}
 el.style.background=color;
 el.innerHTML='<div style="color:#fff;font:800 12px Arial;opacity:.9">TAGS × WEBHOOKS · LIVE TEST</div>'
  +'<div style="color:#fff;font:800 18px Arial;margin-top:4px">'+title+'</div>'
  +'<div style="color:#fef3c7;font:600 13px Arial;margin-top:6px">'+detail+'</div>';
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


def find_tags_in_payload(payload) -> dict:
    """Search nested payload for tag-like structures."""
    found = {"keys": [], "values_snip": [], "has_tags_key": False}

    def walk(obj, path=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                p = f"{path}.{k}" if path else k
                if re.search(r"tag|dataField|data_field|postCall|post_call|classifier", k, re.I):
                    found["keys"].append(p)
                    found["has_tags_key"] = True
                    found["values_snip"].append(f"{p}={json.dumps(v)[:200]}")
                walk(v, p)
        elif isinstance(obj, list):
            for i, v in enumerate(obj[:50]):
                walk(v, f"{path}[{i}]")

    walk(payload)
    return found


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    print("HOOK", HOOK)
    print("VIEW", VIEW)
    before = {h["uuid"] for h in list_fa()}

    results = {
        "hook": HOOK,
        "view": VIEW,
        "at": datetime.now(timezone.utc).isoformat(),
        "tag_types": {},
        "existing_tags_ui": "",
        "session_id": "—",
        "history_tags": {},
        "webhook_events": [],
        "payload_tag_analysis": [],
        "verdicts": {},
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            slow_mo=70,
            args=[
                "--no-sandbox",
                "--disable-http2",
                "--ozone-platform=x11",
                "--start-fullscreen",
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

        # ---------- 1) Post-call tags inventory ----------
        banner(page, "Step 1 · Inspect Post-call tags types", "Looking for Text / Number / Date + existing tags", "#1d4ed8")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/post-call-tags")
        time.sleep(2)
        tags_page = body(page)
        results["existing_tags_ui"] = tags_page[:2500]
        page.screenshot(path=str(OUT / "TAGS_UI_LIST.png"), type="png")

        # Open New tag dialog
        try:
            page.evaluate(
                """()=>{const b=[...document.querySelectorAll('button')].filter(x=>/New tag/i.test(x.innerText||'')); if(b.length) b[b.length-1].click();}"""
            )
            time.sleep(1.5)
        except Exception as e:
            print("new tag click", e)
        dialog = ""
        try:
            if page.locator("[role=dialog]").count():
                dialog = page.locator("[role=dialog]").inner_text()
        except Exception:
            dialog = body(page)
        results["tag_types"] = {
            "dialog_snip": dialog[:1500],
            "has_Text": bool(re.search(r"\bText\b", dialog)),
            "has_Number": bool(re.search(r"\bNumber\b", dialog)),
            "has_Date": bool(re.search(r"\bDate\b", dialog)),
            "has_YesNo": bool(re.search(r"Yes\s*/\s*No|Yes/No|\bBoolean\b", dialog, re.I)),
            "has_Choice": bool(re.search(r"\bChoice\b", dialog, re.I)),
            "has_Score": bool(re.search(r"\bScore\b", dialog, re.I)),
        }
        print("tag_types", results["tag_types"])
        page.screenshot(path=str(OUT / "TAGS_NEW_DIALOG.png"), type="png")
        # Close dialog
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        try:
            page.get_by_role("button", name=re.compile(r"Cancel", re.I)).first.click(timeout=2000)
        except Exception:
            pass

        # List existing tag names from page (do not delete)
        existing_names = re.findall(r"(?m)^([A-Za-z][A-Za-z0-9 _\-]{1,40})$", tags_page)
        # better: scrape table-like rows
        try:
            names = page.evaluate(
                """()=>[...document.querySelectorAll('table tr td:first-child, [data-slot="table"] tr td:first-child, main li, main h3, main h4')]
                  .map(e=>(e.innerText||'').trim()).filter(t=>t && t.length<60).slice(0,40)"""
            )
        except Exception:
            names = []
        results["existing_tag_names"] = names
        print("existing_tag_names", names[:20])

        # ---------- 2) Create webhook ----------
        banner(page, "Step 2 · Create OWN webhook → webhook.site", HOOK, "#1d4ed8")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/webhooks")
        time.sleep(1)
        r = ctx.request.post(
            "https://api-staging.flexagents.ai/v1/webhook/create",
            data={
                "orgId": ORG,
                "agentId": AGENT,
                "webhook": {
                    "enabled": True,
                    "url": HOOK,
                    "events": ["call.ended", "call.analyzed", "call.failed"],
                },
            },
            headers=AUTH,
        )
        wid = None
        if r.status in (200, 201):
            wid = (r.json() or {}).get("webhook", {}).get("id")
            if wid:
                CREATED.append(wid)
        print("webhook", wid, r.status)
        results["webhook_id"] = wid

        # ---------- 3) Live call ----------
        banner(page, "Step 3 · Real Test Agent call", "Start → speak (for tags) → End call", "#047857")
        goto(page, f"/organization/{ORG}/agent/{AGENT}/test")
        time.sleep(1.5)
        started = ensure_call_started(page)
        print("started", started)
        time.sleep(2)
        capture_sid(page)
        if started:
            # Speak content that might populate Yes/No / Choice / Score tags if configured
            try:
                say(
                    page,
                    "Hello. I need a ride tomorrow at 3 pm. My name is QA Tester. "
                    "Yes I confirm. Score this call five. Choice option A. Thank you.",
                )
            except Exception as e:
                print("say", e)
            time.sleep(6)
            capture_sid(page)
        banner(page, f"Step 4 · Hang up · SID {SID}", "Then poll webhook.site for call.analyzed + tags", "#b45309")
        t_hang = time.time()
        ended = end_call(page) if started else False
        print("ended", ended, "SID", SID)
        results["session_id"] = SID
        results["started"] = started
        results["ended"] = ended
        page.screenshot(path=str(OUT / "TAGS_WH_AFTER_HANGUP.png"), type="png")

        # ---------- 4) Poll webhook.site ----------
        timeline = []
        seen = set(before)
        while time.time() - t_hang < 120:
            for h in list_fa():
                if h["uuid"] in seen:
                    continue
                seen.add(h["uuid"])
                tag_info = find_tags_in_payload(h["payload"])
                entry = {
                    "elapsed_s": round(time.time() - t_hang, 1),
                    "created_at": h["created_at"],
                    "test": h["test"],
                    "event": h["event"],
                    "view": h["view"],
                    "tag_info": tag_info,
                    "payload": h["payload"] if isinstance(h["payload"], dict) else {"raw": h["content"][:2000]},
                }
                timeline.append(entry)
                print("HIT", h["event"], "test=", h["test"], "tags=", tag_info["has_tags_key"], "keys=", tag_info["keys"][:8])
            live_analyzed = [x for x in timeline if not x["test"] and x["event"] == "call.analyzed"]
            live_ended = [x for x in timeline if not x["test"] and x["event"] == "call.ended"]
            banner(
                page,
                f"Polling webhooks · {int(time.time()-t_hang)}s · ended={len(live_ended)} analyzed={len(live_analyzed)}",
                f"SID={SID} · looking for tags in call.analyzed payload",
                "#1d4ed8",
            )
            if live_ended and live_analyzed:
                # wait a bit more for any late fields
                if time.time() - t_hang > 70:
                    break
            time.sleep(5)

        results["webhook_events"] = [
            {
                "elapsed_s": x["elapsed_s"],
                "event": x["event"],
                "test": x["test"],
                "view": x["view"],
                "tag_keys": x["tag_info"]["keys"],
                "tag_snips": x["tag_info"]["values_snip"][:5],
                "payload_data_keys": list((x["payload"].get("data") or {}).keys())
                if isinstance(x.get("payload"), dict)
                else [],
                "full_payload": x["payload"],
            }
            for x in timeline
            if not x["test"]
        ]

        # ---------- 5) History Tags tab ----------
        banner(page, "Step 5 · History Tags tab", f"Open conversation {SID}", "#1d4ed8")
        hist_tags_text = ""
        tags_tab_ok = False
        if SID and SID != "—":
            goto(page, f"/organization/{ORG}/history/{SID}")
            time.sleep(2)
            try:
                page.get_by_role("tab", name=re.compile(r"Tags", re.I)).first.click(timeout=4000)
                tags_tab_ok = True
                time.sleep(1.5)
            except Exception:
                try:
                    page.get_by_text(re.compile(r"^Tags$", re.I)).first.click(timeout=3000)
                    tags_tab_ok = True
                    time.sleep(1.5)
                except Exception as e:
                    print("tags tab", e)
            hist_tags_text = body(page)[:3000]
            page.screenshot(path=str(OUT / "TAGS_HISTORY_TAB.png"), type="png")
        results["history_tags"] = {
            "tab_opened": tags_tab_ok,
            "snip": hist_tags_text[:2000],
            "mentions_yes_no": bool(re.search(r"Yes\s*/\s*No|Yes|No", hist_tags_text, re.I)),
            "mentions_choice": bool(re.search(r"Choice", hist_tags_text, re.I)),
            "mentions_score": bool(re.search(r"Score", hist_tags_text, re.I)),
            "mentions_text_type": bool(re.search(r"\bText\b", hist_tags_text)),
        }

        # ---------- Verdicts ----------
        tt = results["tag_types"]
        live_analyzed = [x for x in results["webhook_events"] if x["event"] == "call.analyzed"]
        live_ended = [x for x in results["webhook_events"] if x["event"] == "call.ended"]
        any_tag_in_payload = any(x["tag_keys"] for x in results["webhook_events"])
        analyzed_has_rich_data = False
        analyzed_payload_snip = ""
        if live_analyzed:
            pl = live_analyzed[0]["full_payload"]
            analyzed_payload_snip = json.dumps(pl)[:800]
            data = pl.get("data") if isinstance(pl, dict) else {}
            # rich if more than orgId/agentId
            if isinstance(data, dict) and len(data.keys()) > 2:
                analyzed_has_rich_data = True
            if any_tag_in_payload:
                analyzed_has_rich_data = True

        results["verdicts"] = {
            "F7_Text_type_available": "PASS" if tt.get("has_Text") else "FAIL",
            "F7_Number_type_available": "PASS" if tt.get("has_Number") else "FAIL",
            "F7_Date_type_available": "PASS" if tt.get("has_Date") else "FAIL",
            "legacy_types_YesNo_Choice_Score": "PASS"
            if (tt.get("has_YesNo") or tt.get("has_Choice") or tt.get("has_Score"))
            else "FAIL",
            "live_call_ended_delivered": "PASS" if live_ended else "FAIL",
            "live_call_analyzed_delivered": "PASS" if live_analyzed else "FAIL",
            "tags_in_webhook_payload": "PASS" if any_tag_in_payload else "FAIL",
            "history_tags_tab": "PASS" if tags_tab_ok else "FAIL",
            "notes": (
                "F7 AC needs Text/Number/Date on Tags + in webhook payload. "
                "Legacy Yes/No·Choice·Score may exist; check if values appear in analyzed payload."
            ),
            "analyzed_payload_snip": analyzed_payload_snip,
            "analyzed_has_rich_data": analyzed_has_rich_data,
        }

        banner(
            page,
            f"DONE · tags_in_payload={'YES' if any_tag_in_payload else 'NO'} · analyzed={'YES' if live_analyzed else 'NO'}",
            f"Text={tt.get('has_Text')} Number={tt.get('has_Number')} Date={tt.get('has_Date')} SID={SID}",
            "#047857" if any_tag_in_payload else "#dc2626",
        )
        page.screenshot(path=str(OUT / "TAGS_WEBHOOKS_FINAL.png"), type="png")
        time.sleep(8)

        for w in list(CREATED):
            ctx.request.post(
                "https://api-staging.flexagents.ai/v1/webhook/delete",
                data={"orgId": ORG, "agentId": AGENT, "webhookId": w},
                headers=AUTH,
            )
            print("deleted", w)
        ctx.close()
        browser.close()

    # Write reports
    (OUT / "TAGS_WEBHOOKS_TEST.json").write_text(json.dumps(results, indent=2, default=str))
    lines = [
        "TAGS × WEBHOOKS — LIVE TEST RESULTS",
        "=" * 50,
        f"Hook: {HOOK}",
        f"View: {VIEW}",
        f"Session ID: {SID}",
        f"Webhook ID: {results.get('webhook_id')}",
        f"Started={started} Ended={ended}",
        "",
        "TAG TYPES (New tag dialog):",
        json.dumps(results["tag_types"], indent=2),
        "",
        "EXISTING TAG NAMES (UI scrape, not deleted):",
        json.dumps(results.get("existing_tag_names"), indent=2),
        "",
        "LIVE WEBHOOK EVENTS:",
    ]
    for ev in results["webhook_events"]:
        lines.append(
            f"  - {ev['event']} @ {ev['elapsed_s']}s keys={ev['payload_data_keys']} "
            f"tag_keys={ev['tag_keys']} view={ev['view']}"
        )
    lines += [
        "",
        "HISTORY TAGS TAB:",
        json.dumps(results["history_tags"], indent=2),
        "",
        "VERDICTS:",
        json.dumps(results["verdicts"], indent=2),
        "",
        "Evidence PNGs: TAGS_UI_LIST.png TAGS_NEW_DIALOG.png TAGS_HISTORY_TAB.png "
        "TAGS_WH_AFTER_HANGUP.png TAGS_WEBHOOKS_FINAL.png",
    ]
    (OUT / "TAGS_WEBHOOKS_TEST.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print("WROTE", OUT / "TAGS_WEBHOOKS_TEST.txt")


if __name__ == "__main__":
    main()
