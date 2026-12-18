#!/usr/bin/env python3
"""Round 3 — fix React URL fill + New-tag dialog; PASS/FAIL only updates."""
from __future__ import annotations

import json
import re
import textwrap
import time
import urllib.request
from collections import Counter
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
OUT = ROOT / "eval/reports/gific223_hard_retest"
EV, BOX = OUT / "evidence_r3", OUT / "boxed"
DESK = Path("/home/senarios/Desktop/GIFIC223_vertical_history")
for d in (OUT, EV, BOX, DESK):
    d.mkdir(parents=True, exist_ok=True)

PREV = OUT / "results.json"
CHECKS: dict[str, dict] = {}
NOTES: list[str] = []
if PREV.exists():
    data = json.loads(PREV.read_text())
    for c in data.get("checks") or []:
        CHECKS[c["key"]] = c
    NOTES.append("--- ROUND 3 ---")


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def overlay(page, text: str) -> None:
    try:
        page.evaluate(
            """(t)=>{let el=document.getElementById('qa-live');
 if(!el){el=document.createElement('div');el.id='qa-live';
 el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#111;color:#fde68a;padding:10px 14px;font:700 14px Arial';
 document.body.appendChild(el);}
 el.textContent=t;}""",
            text[:220],
        )
    except Exception:
        pass


def goto(page, path: str) -> None:
    page.goto(BASE + path if not path.startswith("http") else path, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=40000)
    except Exception:
        pass
    time.sleep(1)
    ensure_logged_in(page)


def shot(page, name: str) -> Path:
    try:
        page.evaluate("()=>{const el=document.getElementById('qa-live'); if(el) el.remove();}")
    except Exception:
        pass
    # do NOT Escape — closes sheets
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), type="png")
    return p


def box_image(src, key, status, title, reasons, session_id):
    colors = {"PASS": ("#14532d", "#dcfce7", "#16a34a"), "FAIL": ("#7f1d1d", "#fee2e2", "#dc2626")}
    fg, bg, boxc = colors[status]
    img = Image.open(src).convert("RGB")
    W, H = img.size
    scale = 2 if W >= 2000 else 1
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18 * scale)
    font_sm = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14 * scale)
    font_badge = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20 * scale)
    framed = img.copy()
    draw = ImageDraw.Draw(framed)
    for t in range(4 * scale):
        draw.rectangle([6 * scale - t, 6 * scale - t, W - 6 * scale + t, H - 6 * scale + t], outline=boxc)
    draw.rectangle([14 * scale, 14 * scale, 14 * scale + 150 * scale, 14 * scale + 44 * scale], fill=boxc)
    draw.text((22 * scale, 22 * scale), status, fill="white", font=font_badge)
    sid = session_id or "—"
    sid_label = f"Session ID: {sid}"
    bb = draw.textbbox((0, 0), sid_label, font=font_sm)
    sw = bb[2] - bb[0] + 28 * scale
    sh = bb[3] - bb[1] + 18 * scale
    sx = W - sw - 18 * scale
    draw.rectangle([sx, 14 * scale, sx + sw, 14 * scale + sh], fill="#0f172a")
    draw.text((sx + 14 * scale, 18 * scale), sid_label, fill="#f8fafc", font=font_sm)
    lines = [f"{key} | {status}", title, f"SESSION ID: {sid}", ""] + [f"• {r}" for r in reasons]
    tmp = Image.new("RGB", (W, 2000 * scale), bg)
    dr = ImageDraw.Draw(tmp)
    y = 14 * scale
    wrap = max(55, W // (8 * scale))
    for i, line in enumerate(lines):
        fnt = font if i < 2 else font_sm
        color = "#0f172a" if i == 2 else fg
        for w in textwrap.wrap(line, wrap) or [""]:
            if i == 2:
                tb = dr.textbbox((16 * scale, y), w, font=fnt)
                dr.rectangle([12 * scale, y - 4 * scale, W - 12 * scale, tb[3] + 6 * scale], fill="#fde68a")
            dr.text((16 * scale, y), w, fill=color, font=fnt)
            y = dr.textbbox((16 * scale, y), w, font=fnt)[3] + 5 * scale
    bh = min(y + 14 * scale, 900 * scale)
    out = Image.new("RGB", (W, H + bh), (255, 255, 255))
    out.paste(tmp.crop((0, 0, W, bh)), (0, 0))
    out.paste(framed, (0, bh))
    for old in DESK.glob(f"*_{key}.png"):
        try:
            old.unlink()
        except Exception:
            pass
    dest = BOX / f"{status}_{key}.png"
    out.save(dest, format="PNG", optimize=False)
    out.save(DESK / f"{status}_{key}.png", format="PNG", optimize=False)
    return dest


def upsert(key, title, status, notes, evidence, reasons, session_id=None):
    boxed = box_image(evidence, key, status, title, reasons, session_id)
    CHECKS[key] = {
        "key": key,
        "title": title,
        "status": status,
        "notes": notes,
        "reasons": reasons,
        "evidence": str(evidence),
        "boxed": str(boxed.relative_to(ROOT)),
        "boxed_uri": boxed.resolve().as_uri(),
        "desktop": str((DESK / f"{status}_{key}.png").resolve()),
        "session_id": session_id,
        "at": datetime.now(timezone.utc).isoformat(),
        "round": 3,
    }
    print(f"[R3 {status}] {key}: {notes[:160]}", flush=True)


def react_fill(page, locator, value: str) -> str:
    """Fill controlled React inputs so value sticks."""
    locator.first.click(timeout=5000)
    time.sleep(0.2)
    # select all + type
    locator.first.press("Control+a")
    locator.first.press("Backspace")
    locator.first.type(value, delay=15)
    time.sleep(0.3)
    # also set via native setter + input/change events
    page.evaluate(
        """([sel, val]) => {
          const el = document.querySelector(sel);
          if(!el) return false;
          const proto = window.HTMLInputElement.prototype;
          const desc = Object.getOwnPropertyDescriptor(proto, 'value');
          desc.set.call(el, val);
          el.dispatchEvent(new Event('input', {bubbles:true}));
          el.dispatchEvent(new Event('change', {bubbles:true}));
          return el.value;
        }""",
        ["input[type=url]", value],
    )
    time.sleep(0.2)
    try:
        return locator.first.input_value()
    except Exception:
        return ""


def create_webhook_site():
    req = urllib.request.Request(
        "https://webhook.site/token",
        data=b"{}",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    return {"uuid": data["uuid"], "url": f"https://webhook.site/{data['uuid']}"}


def fetch_requests(uuid: str) -> list:
    try:
        url = f"https://webhook.site/token/{uuid}/requests?sorting=newest&per_page=50"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
        return data if isinstance(data, list) else (data.get("data") or [])
    except Exception as e:
        NOTES.append(f"fetch: {e}")
        return []


def write_html(sid, wh):
    ordered = [
        "V-WEBHOOK-SETUP",
        "V-LIVE-CALL",
        "V-HISTORY-DETAIL",
        "H-SID-SEARCH",
        "H-TAGS-TAB",
        "H-EXPORT",
        "V-DELIVERY",
        "V-TAG-TYPES",
    ]
    checks = [CHECKS[k] for k in ordered if k in CHECKS]
    c = Counter(r["status"] for r in checks)
    (OUT / "results.json").write_text(
        json.dumps(
            {"at": datetime.now(timezone.utc).isoformat(), "counts": dict(c), "checks": checks, "notes": NOTES[-60:], "webhook": wh, "session_id": sid, "round": 3},
            indent=2,
        )
    )
    meta = {
        "V-WEBHOOK-SETUP": ("TC-01", "Configure post-call webhook"),
        "V-LIVE-CALL": ("TC-02", "Start and end a Test call"),
        "V-HISTORY-DETAIL": ("TC-03", "History detail after call"),
        "H-SID-SEARCH": ("TC-04", "History Session ID search"),
        "H-TAGS-TAB": ("TC-05", "History Tags tab"),
        "H-EXPORT": ("TC-06", "Export conversation"),
        "V-DELIVERY": ("TC-07", "call.ended / call.analyzed delivery"),
        "V-TAG-TYPES": ("TC-08", "Tag types Text / Number / Date"),
    }
    parts = [
        "<!DOCTYPE html><html><head><meta charset=utf-8><title>GIFIC-223 R3 PASS/FAIL</title>",
        "<style>body{margin:0;background:#f1f5f9;font-family:system-ui}.wrap{max-width:1080px;margin:0 auto;padding:28px}",
        ".hero{background:#0f172a;color:#fff;padding:24px;border-radius:14px}code{background:#334155;padding:2px 8px;border-radius:6px}</style></head><body><div class=wrap>",
        "<div class=hero><h1 style='margin:0 0 8px'>GIFIC-223 Round 3 — PASS/FAIL only</h1>",
        f"<p>Session ID: <code>{sid or '—'}</code></p>",
        f"<p><b style='background:#dcfce7;color:#14532d;padding:6px 10px;border-radius:8px'>PASS {c.get('PASS',0)}</b> ",
        f"<b style='background:#fee2e2;color:#7f1d1d;padding:6px 10px;border-radius:8px'>FAIL {c.get('FAIL',0)}</b></p></div>",
    ]
    for r in checks:
        tid, title = meta.get(r["key"], (r["key"], r["title"]))
        color = "#16a34a" if r["status"] == "PASS" else "#dc2626"
        bg = "#dcfce7" if r["status"] == "PASS" else "#fee2e2"
        fg = "#14532d" if r["status"] == "PASS" else "#7f1d1d"
        reasons = "".join(f"<li>{x}</li>" for x in r.get("reasons") or [])
        img = Path(r["desktop"]).name
        parts.append(
            f"<article style='margin:28px 0;border:2px solid {color};border-radius:14px;overflow:hidden;background:#fff'>"
            f"<header style='background:{bg};color:{fg};padding:16px 18px;display:flex;justify-content:space-between;align-items:center'>"
            f"<div><div style='font:800 13px system-ui'>{tid} · {r['key']}</div><h2 style='margin:4px 0 0;font:800 20px system-ui'>{title}</h2></div>"
            f"<div style='background:{color};color:#fff;padding:8px 14px;border-radius:999px;font:800 14px system-ui'>{r['status']}</div></header>"
            f"<div style='padding:18px'><p style='background:#fef3c7;display:inline-block;padding:6px 10px;border-radius:6px;font-weight:700'>Session ID: <code>{r.get('session_id') or '—'}</code></p>"
            f"<h3>Result reason</h3><ul>{reasons}</ul><img src='{img}' style='max-width:100%;border:1px solid #cbd5e1;border-radius:8px'/></div></article>"
        )
    parts.append("</div></body></html>")
    (DESK / "TEST_CASES.html").write_text("\n".join(parts))
    (OUT / "TEST_CASES.html").write_text("\n".join(parts))
    (OUT / "REPORT.md").write_text(
        f"# R3 PASS/FAIL\n\nPASS {c.get('PASS',0)} FAIL {c.get('FAIL',0)}\nSID `{sid}`\n\n"
        + "\n".join(f"- **{r['status']}** {r['key']}: {'; '.join(r['reasons'][:2])}" for r in checks)
        + "\n"
    )


def main():
    wh = create_webhook_site()
    api = []
    sid = CHECKS.get("V-LIVE-CALL", {}).get("session_id")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            slow_mo=80,
            args=["--no-sandbox", "--disable-http2", "--force-device-scale-factor=2"],
        )
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=2)
        page = ctx.new_page()

        def on_resp(resp):
            try:
                if "webhook" in resp.url.lower() and resp.request.method in ("POST", "PUT", "PATCH", "DELETE"):
                    body_txt = ""
                    try:
                        body_txt = resp.text()[:500]
                    except Exception:
                        pass
                    api.append({"url": resp.url, "status": resp.status, "method": resp.request.method, "body": body_txt})
            except Exception:
                pass

        page.on("response", on_resp)
        last_err = None
        for attempt in range(1, 6):
            try:
                staging_login(page)
                last_err = None
                break
            except Exception as e:
                last_err = e
                NOTES.append(f"login attempt {attempt}: {e}")
                time.sleep(3 * attempt)
        if last_err:
            raise last_err

        # ===== Webhook create with React fill =====
        overlay(page, "R3 webhook React fill + Create")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
        page.get_by_role("button", name=re.compile(r"New Webhook|Create your first webhook", re.I)).first.click(timeout=8000)
        time.sleep(1.5)
        page.wait_for_selector("input[type=url]", timeout=15000)
        url_loc = page.locator("input[type=url]")
        got = react_fill(page, url_loc, wh["url"])
        NOTES.append(f"url_after_fill={got!r}")

        # Check event checkboxes in dialog (best-effort; don't hang the run)
        dlg = page.locator("[role=dialog]")
        try:
            boxes = dlg.locator("input[type=checkbox]")
            n = min(boxes.count(), 6)
            for i in range(n):
                try:
                    box = boxes.nth(i)
                    if not box.is_checked():
                        box.check(force=True, timeout=3000)
                except Exception as e:
                    NOTES.append(f"checkbox {i}: {e}")
                    try:
                        boxes.nth(i).click(force=True, timeout=2000)
                    except Exception as e2:
                        NOTES.append(f"checkbox click {i}: {e2}")
        except Exception as e:
            NOTES.append(f"checkbox loop: {e}")
        # Also click Call analyzed / Call failed labels
        for lab in ("Call analyzed", "Call failed", "Call ended"):
            try:
                if dlg.get_by_text(lab, exact=False).count():
                    dlg.get_by_text(lab, exact=False).first.click(timeout=1500)
            except Exception:
                pass
        time.sleep(0.5)
        p_form = shot(page, "R3_form_filled")
        url_val = ""
        try:
            url_val = url_loc.first.input_value()
        except Exception:
            pass

        # Create webhook — resilient click
        created_click = False
        for sel in (
            "[role=dialog] button:has-text('Create webhook')",
            "button:has-text('Create webhook')",
            "[role=dialog] button[type=submit]",
            "button:has-text('Save')",
        ):
            try:
                loc = page.locator(sel)
                if loc.count():
                    loc.last.click(timeout=4000, force=True)
                    created_click = True
                    break
            except Exception as e:
                NOTES.append(f"create click {sel}: {e}")
        if not created_click:
            try:
                page.evaluate("""() => {
                  const b=[...document.querySelectorAll('button')].find(x=>/Create webhook/i.test(x.innerText||''));
                  if(b) b.click();
                }""")
                created_click = True
            except Exception as e:
                NOTES.append(f"create evaluate: {e}")
        time.sleep(3)
        p_after = shot(page, "R3_after_create")
        # list
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
        time.sleep(2)
        p_list = shot(page, "R3_list")
        saved = "webhook.site" in body(page)
        NOTES.append(f"api={api} created_click={created_click} url_val={url_val!r}")
        (OUT / "r3_webhook_api.json").write_text(json.dumps({"api": api, "url_val": url_val, "created_click": created_click}, indent=2))

        if saved:
            upsert(
                "V-WEBHOOK-SETUP",
                "Temporary webhook endpoint configured",
                "PASS",
                f"saved {wh['url']}",
                p_list,
                [f"URL field value: {url_val!r}", "List shows webhook.site", f"API: {api[-5:]}"],
            )
        else:
            upsert(
                "V-WEBHOOK-SETUP",
                "Temporary webhook endpoint configured",
                "FAIL",
                f"create failed url_val={url_val!r} click={created_click}",
                p_form if url_val else p_after,
                [
                    f"URL input after React fill: {url_val!r}",
                    f"Create clicked={created_click}",
                    f"API webhook calls: {api}",
                    "List still empty after create attempt",
                ],
            )

        # ===== Tag types =====
        overlay(page, "R3 New tag dialog types")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/post-call-tags")
        time.sleep(2)
        # force click New tag — multiple strategies
        opened = False
        for strat in range(4):
            try:
                if strat == 0:
                    page.get_by_role("button", name=re.compile(r"New tag", re.I)).last.click(timeout=4000, force=True)
                elif strat == 1:
                    page.locator("button:has-text('New tag')").last.click(timeout=4000, force=True)
                elif strat == 2:
                    page.evaluate("""() => {
                      const btns=[...document.querySelectorAll('button')].filter(b=>/New tag/i.test(b.innerText));
                      if(btns.length) btns[btns.length-1].click();
                    }""")
                else:
                    page.get_by_text("+ New tag", exact=False).last.click(timeout=4000, force=True)
                time.sleep(1.5)
                if page.locator("[role=dialog]").count():
                    opened = True
                    break
            except Exception as e:
                NOTES.append(f"new tag strat {strat}: {e}")

        p_dlg = shot(page, "R3_new_tag")
        opts = []
        types_hit = {"text": False, "number": False, "date": False}
        dlg_text = ""
        if opened:
            dlg = page.locator("[role=dialog]")
            try:
                dlg_text = dlg.first.inner_text()
            except Exception:
                dlg_text = ""
            # open type select
            for sel in ("[role=combobox]", "select", "button[aria-haspopup='listbox']", "[data-slot='select-trigger']"):
                try:
                    if dlg.locator(sel).count():
                        dlg.locator(sel).first.click(timeout=2000)
                        time.sleep(1)
                        break
                except Exception:
                    pass
            # try click label Type then open
            try:
                if dlg.get_by_text("Type", exact=True).count():
                    # click the control near Type
                    dlg.get_by_text("Type", exact=True).first.click()
                    page.keyboard.press("Tab")
                    page.keyboard.press("Enter")
                    time.sleep(0.8)
            except Exception:
                pass
            opts = page.evaluate(
                """() => [...document.querySelectorAll('[role=option], option, [cmdk-item], [data-radix-collection-item]')]
                  .map(e=>(e.textContent||'').trim()).filter(Boolean).filter((v,i,a)=>a.indexOf(v)===i).slice(0,40)"""
            )
            blob = dlg_text + "\n" + "\n".join(opts or [])
            types_hit = {
                "text": bool(re.search(r"\bText\b", blob)),
                "number": bool(re.search(r"\bNumber\b", blob)),
                "date": bool(re.search(r"\bDate\b", blob)),
            }
            p_dlg = shot(page, "R3_tag_types_open")
            page.keyboard.press("Escape")

        NOTES.append(f"tag dialog opened={opened} opts={opts} types={types_hit} dlg={dlg_text[:300]!r}")
        if types_hit["text"] and types_hit["number"] and types_hit["date"]:
            upsert(
                "V-TAG-TYPES",
                "Text/Number/Date tag types available",
                "PASS",
                f"opts={opts}",
                p_dlg,
                [f"New tag dialog opened={opened}", f"Options: {opts}", f"Dialog snippet: {dlg_text[:200]}"],
                sid,
            )
        else:
            upsert(
                "V-TAG-TYPES",
                "Text/Number/Date tag types available",
                "FAIL",
                f"opened={opened} types={types_hit}",
                p_dlg,
                [
                    f"New tag dialog opened={opened}",
                    f"Types found: {types_hit}",
                    f"Options: {opts}",
                    f"Dialog text: {dlg_text[:240] or '(empty — dialog did not open)'}",
                ],
                sid,
            )

        # ===== If webhook saved: new call + delivery =====
        if saved:
            overlay(page, "R3 live call for delivery")
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
            started = ensure_call_started(page)
            time.sleep(2)
            m = re.search(r"\bCall\s+([0-9a-f]{16,})\b", body(page), re.I)
            sid = m.group(1) if m else sid
            if started:
                say(page, f"R3 delivery probe {datetime.now(timezone.utc).strftime('%H%M%S')}")
                time.sleep(3)
            t0 = time.time()
            for sel in ("button:has-text('End call')", "button:has-text('Hang up')", "button:has-text('End')"):
                try:
                    if page.locator(sel).count():
                        page.locator(sel).first.click()
                        break
                except Exception:
                    pass
            # poll
            deliveries = []
            while time.time() - t0 < 95:
                deliveries = fetch_requests(wh["uuid"])
                if deliveries:
                    break
                time.sleep(5)
            try:
                page.goto(wh["url"], wait_until="domcontentloaded", timeout=60000)
                time.sleep(1)
            except Exception:
                pass
            p_d = shot(page, "R3_delivery")
            kinds = []
            for req in deliveries:
                blob = json.dumps(req)[:4000]
                if re.search(r"call\.ended", blob, re.I):
                    kinds.append("call.ended")
                if re.search(r"call\.analyzed", blob, re.I):
                    kinds.append("call.analyzed")
            kinds = sorted(set(kinds))
            if "call.ended" in kinds and "call.analyzed" in kinds:
                upsert(
                    "V-DELIVERY",
                    "call.ended / call.analyzed received",
                    "PASS",
                    f"kinds={kinds} n={len(deliveries)}",
                    p_d,
                    [f"Kinds: {kinds}", f"Count: {len(deliveries)}", f"Elapsed≈{time.time()-t0:.1f}s"],
                    sid,
                )
            else:
                upsert(
                    "V-DELIVERY",
                    "call.ended / call.analyzed received",
                    "FAIL",
                    f"kinds={kinds} n={len(deliveries)}",
                    p_d,
                    [f"Saved endpoint {wh['url']}", f"Kinds: {kinds}", f"Count: {len(deliveries)}"],
                    sid,
                )
            # cleanup webhook
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
            try:
                if page.get_by_text("webhook.site", exact=False).count():
                    page.get_by_text("webhook.site", exact=False).first.click()
                    time.sleep(1)
                    if page.get_by_role("button", name=re.compile(r"Delete", re.I)).count():
                        page.get_by_role("button", name=re.compile(r"Delete", re.I)).first.click()
                        time.sleep(1)
            except Exception as e:
                NOTES.append(f"cleanup: {e}")

        ctx.close()
        browser.close()

    write_html(sid, wh)
    print(json.dumps({k: v["status"] for k, v in CHECKS.items()}, indent=2))
    print("TEST_CASES", (DESK / "TEST_CASES.html").resolve().as_uri())


if __name__ == "__main__":
    main()
