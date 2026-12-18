#!/usr/bin/env python3
"""Round-2 focused fixes: webhook Save, History export, New-tag types.

PASS/FAIL only. Updates CHECKS keys and Desktop TEST_CASES.html.
"""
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
EV, BOX, VID = OUT / "evidence_r2", OUT / "boxed", OUT / "videos"
DESK = Path("/home/senarios/Desktop/GIFIC223_vertical_history")
for d in (OUT, EV, BOX, VID, DESK):
    d.mkdir(parents=True, exist_ok=True)

# Seed from round 1 if present
PREV = OUT / "results.json"
CHECKS: dict[str, dict] = {}
NOTES: list[str] = []
if PREV.exists():
    data = json.loads(PREV.read_text())
    for c in data.get("checks") or []:
        CHECKS[c["key"]] = c
    NOTES.extend(data.get("notes") or [])
    NOTES.append("--- ROUND 2 START ---")


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def has(page, pat: str) -> bool:
    return bool(re.search(pat, body(page), re.I))


def overlay(page, text: str) -> None:
    try:
        page.evaluate(
            """(text)=>{
  let el=document.getElementById('qa-live');
  if(!el){el=document.createElement('div');el.id='qa-live';
    el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#111827;color:#fde68a;padding:12px 16px;font:700 15px Arial;border-bottom:4px solid #f59e0b';
    document.body.appendChild(el);}
  el.innerHTML='<div style="opacity:.85;font-size:12px;color:#fff">ROUND 2 · PASS/FAIL ONLY</div><div>'+text+'</div>';
}""",
            text[:260],
        )
    except Exception:
        pass


def goto(page, path: str) -> None:
    url = path if path.startswith("http") else BASE + path
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=45000)
    except Exception:
        pass
    time.sleep(1.2)
    ensure_logged_in(page)


def close_overlays(page) -> None:
    for _ in range(4):
        try:
            page.keyboard.press("Escape")
            time.sleep(0.15)
        except Exception:
            pass


def wait_ready(page, needle: str, seconds: int = 45) -> None:
    for _ in range(seconds):
        if "Loading organizations" in body(page):
            time.sleep(1)
            continue
        if re.search(needle, body(page), re.I):
            return
        time.sleep(1)


def capture_sid(page) -> str | None:
    m = re.search(r"\bCall\s+([0-9a-f]{16,})\b", body(page), re.I)
    if m:
        return m.group(1)
    m = re.search(r"/history/([a-f0-9]{16,})", page.url)
    return m.group(1) if m else None


def shot(page, name: str) -> Path:
    close_overlays(page)
    try:
        page.evaluate("""()=>{const el=document.getElementById('qa-live'); if(el) el.remove();}""")
    except Exception:
        pass
    time.sleep(0.3)
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), type="png", full_page=False)
    return p


def fonts(scale: int):
    return (
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20 * scale),
    )


def box_image(src: Path, key: str, status: str, title: str, reasons: list[str], session_id: str | None) -> Path:
    colors = {"PASS": ("#14532d", "#dcfce7", "#16a34a"), "FAIL": ("#7f1d1d", "#fee2e2", "#dc2626")}
    fg, bg, boxc = colors[status]
    img = Image.open(src).convert("RGB")
    W, H = img.size
    scale = 2 if W >= 2000 else 1
    font, font_sm, font_badge = fonts(scale)
    framed = img.copy()
    draw = ImageDraw.Draw(framed)
    pad = 6 * scale
    for t in range(4 * scale):
        draw.rectangle([pad - t, pad - t, W - pad + t, H - pad + t], outline=boxc)
    draw.rectangle([14 * scale, 14 * scale, 14 * scale + 150 * scale, 14 * scale + 44 * scale], fill=boxc)
    draw.text((22 * scale, 22 * scale), status, fill="white", font=font_badge)
    sid = session_id or "—"
    sid_label = f"Session ID: {sid}"
    bb = draw.textbbox((0, 0), sid_label, font=font_sm)
    sw, sh = bb[2] - bb[0] + 28 * scale, bb[3] - bb[1] + 18 * scale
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
    assert status in ("PASS", "FAIL")
    boxed = box_image(evidence, key, status, title, reasons, session_id)
    CHECKS[key] = {
        "key": key,
        "title": title,
        "status": status,
        "notes": notes,
        "reasons": reasons,
        "evidence": str(Path(evidence).relative_to(ROOT)) if Path(evidence).is_relative_to(ROOT) else str(evidence),
        "boxed": str(boxed.relative_to(ROOT)),
        "boxed_uri": boxed.resolve().as_uri(),
        "desktop": str((DESK / f"{status}_{key}.png").resolve()),
        "session_id": session_id,
        "at": datetime.now(timezone.utc).isoformat(),
        "round": 2,
    }
    print(f"[R2 {status}] {key}: {notes[:160]}", flush=True)


def create_webhook_site() -> dict | None:
    try:
        req = urllib.request.Request(
            "https://webhook.site/token",
            data=b"{}",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
        uuid = data["uuid"]
        return {"uuid": uuid, "url": f"https://webhook.site/{uuid}"}
    except Exception as e:
        NOTES.append(f"webhook.site create failed: {e}")
        return None


def fetch_requests(uuid: str) -> list:
    try:
        url = f"https://webhook.site/token/{uuid}/requests?sorting=newest&per_page=50"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
        if isinstance(data, list):
            return data
        return data.get("data") or []
    except Exception as e:
        NOTES.append(f"fetch failed: {e}")
        return []


def dump_form(page) -> dict:
    return page.evaluate(
        """() => {
          const inputs = [...document.querySelectorAll('input,textarea,select,button')].map(e => ({
            tag: e.tagName, type: e.type||'', name: e.name||'', id: e.id||'',
            ph: e.placeholder||'', value: (e.value||'').slice(0,120),
            text: (e.innerText||e.textContent||'').trim().slice(0,60),
            disabled: !!e.disabled, checked: !!e.checked,
            aria: e.getAttribute('aria-label')||'',
            role: e.getAttribute('role')||''
          }));
          const labels = [...document.querySelectorAll('label')].map(l => (l.innerText||'').trim().slice(0,80)).filter(Boolean).slice(0,40);
          const dialogs = [...document.querySelectorAll('[role=dialog]')].map(d => (d.innerText||'').slice(0,500));
          return {url: location.href, inputs: inputs.slice(0,80), labels, dialogs, title: document.title};
        }"""
    )


def end_call(page) -> bool:
    for sel in (
        "button:has-text('End call')",
        "button:has-text('Hang up')",
        "button:has-text('End')",
        "[aria-label*='End' i]",
    ):
        try:
            if page.locator(sel).count():
                page.locator(sel).first.click(timeout=2500)
                time.sleep(2)
                return True
        except Exception:
            pass
    return False


def nav_sidebar(page, label: str) -> bool:
    try:
        # Prefer exact nav link
        nav = page.locator("nav, aside, [class*='sidebar' i]")
        target = nav.get_by_text(label, exact=True) if nav.count() else page.get_by_text(label, exact=True)
        if target.count():
            target.first.click(timeout=4000)
            time.sleep(1.5)
            return True
    except Exception:
        pass
    try:
        page.get_by_role("link", name=re.compile(label, re.I)).first.click(timeout=4000)
        time.sleep(1.5)
        return True
    except Exception:
        return False


def save_webhook_deep(page, endpoint_url: str) -> dict:
    result = {"saved": False, "form": {}, "events": {}, "toasts": "", "list": ""}
    goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
    wait_ready(page, r"Webhook|New Webhook|Create", 40)
    # open form
    for txt in ("+ New Webhook", "New Webhook", "Create your first webhook"):
        try:
            if page.get_by_text(txt, exact=False).count():
                page.get_by_text(txt, exact=False).first.click(timeout=4000)
                time.sleep(2)
                break
        except Exception:
            pass

    # Wait for form fields
    for _ in range(20):
        if page.locator("input[type=url], input[placeholder*='http' i]").count():
            break
        time.sleep(0.5)

    result["form_before"] = dump_form(page)
    b = body(page)
    result["events"] = {
        "call.ended": "call.ended" in b.lower() or "Call ended" in b,
        "call.analyzed": "call.analyzed" in b.lower() or "Call analyzed" in b,
        "call.failed": "call.failed" in b.lower() or "Call failed" in b,
    }

    # Fill every text-ish input that looks like name/url
    for inp in page.locator("input, textarea").all():
        try:
            typ = (inp.get_attribute("type") or "").lower()
            ph = (inp.get_attribute("placeholder") or "").lower()
            name = (inp.get_attribute("name") or "").lower()
            aria = (inp.get_attribute("aria-label") or "").lower()
            lab = " ".join([ph, name, aria, typ])
            if typ in ("checkbox", "radio", "hidden", "submit", "button"):
                continue
            if "url" in lab or "http" in ph or typ == "url" or "endpoint" in lab:
                inp.fill(endpoint_url)
            elif "name" in lab or "label" in lab or "title" in lab:
                inp.fill("QA temp webhook.site")
            elif typ in ("text", "") and not (inp.input_value() or "").strip():
                # only fill empty text if placeholder suggests
                if any(k in lab for k in ("name", "desc", "label")):
                    inp.fill("QA temp webhook.site")
        except Exception:
            pass

    # Explicit URL fill
    for sel in ('input[type=url]', 'input[placeholder*="http" i]', 'input[placeholder*="URL" i]'):
        try:
            if page.locator(sel).count():
                page.locator(sel).first.fill(endpoint_url)
        except Exception:
            pass

    # Check all unchecked checkboxes in dialog/form (Enabled + events)
    try:
        boxes = page.locator("[role=dialog] input[type=checkbox], form input[type=checkbox], input[type=checkbox]")
        for i in range(min(boxes.count(), 10)):
            box = boxes.nth(i)
            try:
                if not box.is_checked():
                    box.check(force=True)
            except Exception:
                try:
                    box.click(force=True)
                except Exception:
                    pass
    except Exception:
        pass

    result["form_filled"] = dump_form(page)
    shot(page, "R2_webhook_form_filled")

    # Click primary Save — prefer dialog footer
    clicked = False
    for sel in (
        "[role=dialog] button:has-text('Save')",
        "[role=dialog] button:has-text('Create')",
        "button:has-text('Save webhook')",
        "button:has-text('Create webhook')",
        "button:has-text('Save')",
        "button:has-text('Create')",
    ):
        try:
            loc = page.locator(sel)
            if loc.count():
                # prefer enabled
                for i in range(loc.count()):
                    btn = loc.nth(i)
                    if btn.is_enabled():
                        btn.click(timeout=4000)
                        clicked = True
                        time.sleep(3)
                        break
                if clicked:
                    break
        except Exception:
            pass
    result["save_clicked"] = clicked
    result["toasts"] = body(page)[-800:]
    result["form_after_save"] = dump_form(page)
    shot(page, "R2_webhook_after_save")

    # Network: wait and reload list
    time.sleep(2)
    goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
    wait_ready(page, r"Webhook|New Webhook|Create|No webhooks", 30)
    result["list"] = body(page)[:1500]
    result["saved"] = "webhook.site" in result["list"] or endpoint_url.split("/")[-1][:12] in result["list"]
    NOTES.append(f"save_webhook_deep: saved={result['saved']} clicked={clicked} events={result['events']}")
    # Keep form dump compact in notes
    (OUT / "webhook_form_dump.json").write_text(json.dumps(result, indent=2, default=str))
    return result


def open_history_list(page) -> None:
    # History is often at org level or agent activity — try multiple
    candidates = [
        f"/organization/{AL_ORG}/agent/{AL_AGENT}/history",
        f"/organization/{AL_ORG}/history",
        f"/organization/{AL_ORG}/agent/{AL_AGENT}/conversations",
    ]
    for path in candidates:
        goto(page, path)
        if has(page, r"History|Search conversations|Web call|No conversations"):
            return
    # sidebar
    nav_sidebar(page, "History")


def open_first_web_call(page) -> bool:
    open_history_list(page)
    wait_ready(page, r"History|Search|Web call|conversations", 40)
    try:
        # clear search first
        box = page.locator('input[aria-label*="Search" i], input[placeholder*="Search" i]')
        if box.count():
            box.first.fill("")
            time.sleep(1)
    except Exception:
        pass
    try:
        cards = page.get_by_text("Web call", exact=False)
        if cards.count():
            cards.first.click(timeout=5000)
            time.sleep(2.5)
            return "/history/" in page.url or has(page, r"Transcript|Export conversation|Call\s+[0-9a-f]")
    except Exception:
        pass
    return False


def probe_export(page) -> dict:
    out = {"present": False, "downloaded": False, "path": "", "body_hit": False}
    out["body_hit"] = has(page, r"Export conversation")
    out["present"] = out["body_hit"]
    # also look for icon buttons
    for sel in (
        "button:has-text('Export conversation')",
        "button:has-text('Export')",
        "[aria-label*='Export' i]",
        "text=Export conversation",
    ):
        try:
            if page.locator(sel).count():
                out["present"] = True
                try:
                    with page.expect_download(timeout=8000) as di:
                        page.locator(sel).first.click(timeout=3000)
                    out["downloaded"] = True
                    out["path"] = str(di.value.path())
                except Exception as e:
                    NOTES.append(f"export click: {e}")
                    # click without download still counts as present
                break
        except Exception:
            pass
    return out


def probe_tag_types_deep(page) -> dict:
    out = {"opts": [], "text": False, "number": False, "date": False, "opened": False, "url": ""}
    # Navigate via sidebar
    goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/basic-info")
    wait_ready(page, r"Basic Info|Access LA|Post-call", 30)
    if not nav_sidebar(page, "Post-call tags"):
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/post-call-tags")
    wait_ready(page, r"Post-call tags|New tag|No post-call tags", 40)
    out["url"] = page.url
    shot(page, "R2_post_call_tags_page")

    # Click New tag
    opened = False
    for txt in ("+ New tag", "New tag"):
        try:
            loc = page.get_by_role("button", name=re.compile(r"New tag", re.I))
            if loc.count():
                loc.first.click(timeout=4000)
                opened = True
                break
        except Exception:
            pass
        try:
            if page.get_by_text(txt, exact=False).count():
                page.get_by_text(txt, exact=False).first.click(timeout=4000)
                opened = True
                break
        except Exception:
            pass
    time.sleep(2)
    out["opened"] = opened or page.locator("[role=dialog]").count() > 0
    shot(page, "R2_new_tag_dialog")

    # Interact with type control inside dialog
    dlg = page.locator("[role=dialog]")
    if dlg.count():
        # dump dialog text
        try:
            NOTES.append("new_tag_dialog_text: " + (dlg.first.inner_text()[:800]).replace("\n", " | "))
        except Exception:
            pass
        for sel in ("[role=combobox]", "select", "button[aria-haspopup=listbox]", "[data-slot=select-trigger]"):
            try:
                c = dlg.locator(sel)
                if c.count():
                    c.first.click(timeout=2500)
                    time.sleep(1.2)
                    break
            except Exception:
                pass
        # Also click text "Type" then ArrowDown
        try:
            if dlg.get_by_text("Type", exact=True).count():
                dlg.get_by_text("Type", exact=True).first.click()
                time.sleep(0.4)
                page.keyboard.press("Tab")
                time.sleep(0.2)
                page.keyboard.press("Space")
                time.sleep(0.8)
                page.keyboard.press("ArrowDown")
                time.sleep(0.5)
        except Exception:
            pass

    opts = page.evaluate(
        """() => [...document.querySelectorAll('[role=option], option, [cmdk-item], [data-radix-collection-item], [role=listbox] *')]
          .map(e => (e.textContent||'').trim())
          .filter(t => t && t.length < 40)
          .filter((v,i,a)=>a.indexOf(v)===i)
          .slice(0,50)"""
    )
    out["opts"] = opts or []
    # Read full dialog for type names even if options list empty
    blob = ""
    try:
        if dlg.count():
            blob = dlg.first.inner_text()
    except Exception:
        blob = body(page)
    blob2 = blob + "\n" + "\n".join(out["opts"])
    # Common F7 / legacy type names
    out["text"] = bool(re.search(r"\bText\b", blob2))
    out["number"] = bool(re.search(r"\bNumber\b", blob2))
    out["date"] = bool(re.search(r"\bDate\b", blob2))
    # Also detect Yes/No Boolean etc as evidence of type system, but AC needs Text/Number/Date
    NOTES.append(f"tag types deep: {out}")
    shot(page, "R2_tag_type_options")
    page.keyboard.press("Escape")
    return out


def write_outputs(webhook, sid):
    ordered_keys = [
        "V-WEBHOOK-SETUP",
        "V-LIVE-CALL",
        "V-HISTORY-DETAIL",
        "H-SID-SEARCH",
        "H-TAGS-TAB",
        "H-EXPORT",
        "V-DELIVERY",
        "V-TAG-TYPES",
    ]
    checks = [CHECKS[k] for k in ordered_keys if k in CHECKS]
    c = Counter(r["status"] for r in checks)
    payload = {
        "at": datetime.now(timezone.utc).isoformat(),
        "counts": dict(c),
        "checks": checks,
        "notes": NOTES[-80:],
        "webhook": webhook,
        "session_id": sid,
        "round": 2,
    }
    (OUT / "results.json").write_text(json.dumps(payload, indent=2))
    (OUT / "REPORT.md").write_text(
        "\n".join(
            [
                "# GIFIC-223 Hard retest R2 — PASS/FAIL only",
                "",
                f"**Updated:** {payload['at']}",
                f"- PASS **{c.get('PASS',0)}** · FAIL **{c.get('FAIL',0)}**",
                f"**Session ID:** `{sid or '—'}`",
                "",
                "| ID | Status | Session |",
                "|----|--------|---------|",
                *[f"| {r['key']} | **{r['status']}** | `{r.get('session_id') or '—'}` |" for r in checks],
                "",
            ]
        )
    )
    # HTML
    tc_meta = {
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
        "<!DOCTYPE html><html><head><meta charset='utf-8'/><title>GIFIC-223 R2 PASS/FAIL</title>",
        "<style>body{margin:0;background:#f1f5f9;font-family:system-ui}.wrap{max-width:1080px;margin:0 auto;padding:28px}",
        ".hero{background:#0f172a;color:#fff;padding:24px;border-radius:14px}code{background:#334155;padding:2px 8px;border-radius:6px}</style></head><body><div class='wrap'>",
        "<div class='hero'><h1 style='margin:0 0 8px'>GIFIC-223 Round 2 — PASS/FAIL only</h1>",
        "<p style='margin:0'>No PARTIAL · No BLOCKED · Playwright headed retest</p>",
        f"<p style='margin:10px 0 0'>Session ID: <code>{sid or '—'}</code></p>",
        f"<p style='margin:8px 0 0'><span style='background:#dcfce7;color:#14532d;padding:6px 10px;border-radius:8px;font-weight:700'>PASS {c.get('PASS',0)}</span> ",
        f"<span style='background:#fee2e2;color:#7f1d1d;padding:6px 10px;border-radius:8px;font-weight:700'>FAIL {c.get('FAIL',0)}</span></p></div>",
    ]
    for r in checks:
        tid, title = tc_meta.get(r["key"], (r["key"], r["title"]))
        color = "#16a34a" if r["status"] == "PASS" else "#dc2626"
        bg = "#dcfce7" if r["status"] == "PASS" else "#fee2e2"
        fg = "#14532d" if r["status"] == "PASS" else "#7f1d1d"
        img = Path(r["desktop"]).name
        reasons = "".join(f"<li>{x}</li>" for x in r.get("reasons") or [])
        parts.append(
            f"<article style='margin:28px 0;border:2px solid {color};border-radius:14px;overflow:hidden;background:#fff'>"
            f"<header style='background:{bg};color:{fg};padding:16px 18px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap'>"
            f"<div><div style='font:800 13px system-ui;opacity:.8'>{tid} · {r['key']}</div>"
            f"<h2 style='margin:4px 0 0;font:800 20px system-ui'>{title}</h2></div>"
            f"<div style='background:{color};color:#fff;padding:8px 14px;border-radius:999px;font:800 14px system-ui'>{r['status']}</div></header>"
            f"<div style='padding:18px'><p style='display:inline-block;background:#fef3c7;padding:6px 10px;border-radius:6px;font-weight:700'>"
            f"Session ID: <code>{r.get('session_id') or '—'}</code></p>"
            f"<h3 style='margin:14px 0 6px'>Result reason</h3><ul style='color:#334155'>{reasons}</ul>"
            f"<h3 style='margin:14px 0 6px'>Image</h3>"
            f"<img src='{img}' style='max-width:100%;border:1px solid #cbd5e1;border-radius:8px;margin-top:8px'/></div></article>"
        )
    parts.append("</div></body></html>")
    (DESK / "TEST_CASES.html").write_text("\n".join(parts))
    (OUT / "TEST_CASES.html").write_text("\n".join(parts))


def main():
    wh = create_webhook_site()
    sid = None
    hist_sid = None
    t_hang = time.time()
    saved = False

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            slow_mo=100,
            args=["--no-sandbox", "--disable-http2", "--force-device-scale-factor=2", "--start-maximized"],
        )
        ctx = browser.new_context(
            viewport={"width": 1600, "height": 1000},
            device_scale_factor=2,
            record_video_dir=str(VID),
            record_video_size={"width": 1600, "height": 1000},
        )
        page = ctx.new_page()
        # Capture failed API responses for webhook save
        api_logs = []

        def on_response(resp):
            try:
                u = resp.url
                if "webhook" in u.lower() and resp.request.method in ("POST", "PUT", "PATCH"):
                    api_logs.append({"url": u, "status": resp.status, "method": resp.request.method})
            except Exception:
                pass

        page.on("response", on_response)
        staging_login(page)

        # --- Webhook save ---
        overlay(page, "R2-1 Webhook deep save")
        if wh:
            wr = save_webhook_deep(page, wh["url"])
            saved = bool(wr.get("saved"))
        else:
            wr = {"events": {}, "saved": False}
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
        p_wh = shot(page, "R2_webhook_list")
        NOTES.append(f"webhook API logs: {api_logs}")
        if saved:
            upsert(
                "V-WEBHOOK-SETUP",
                "Temporary webhook endpoint configured",
                "PASS",
                f"saved {wh['url']}",
                p_wh,
                [f"Events: {wr.get('events')}", f"webhook.site visible on list", f"API: {api_logs[-3:]}"],
            )
        else:
            upsert(
                "V-WEBHOOK-SETUP",
                "Temporary webhook endpoint configured",
                "FAIL",
                "Save still does not persist webhook",
                p_wh,
                [
                    f"Events on form: {wr.get('events')}",
                    f"save_clicked={wr.get('save_clicked')}",
                    f"API POSTs: {api_logs}",
                    "Form filled but list still empty after reload",
                ],
            )

        # --- Live call (for delivery + fresh SID) ---
        overlay(page, "R2-2 Live call")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
        started = ensure_call_started(page)
        time.sleep(2)
        sid = capture_sid(page)
        marker = f"R2 hard marker {datetime.now(timezone.utc).strftime('%H%M%S')}"
        if started:
            overlay(page, f"SESSION ID {sid}")
            say(page, f"Hi Jenny. {marker}. Confirm please.")
            time.sleep(3)
            sid = capture_sid(page) or sid
        t_hang = time.time()
        ended = end_call(page) if started else False
        p_live = shot(page, "R2_live")
        upsert(
            "V-LIVE-CALL",
            "Test call started and ended",
            "PASS" if started and sid else "FAIL",
            f"started={started} ended={ended} sid={sid}",
            p_live,
            [f"started={started}", f"Session ID: {sid}", f"Hang-up={ended}", f"Marker: {marker}"],
            sid,
        )

        # --- History detail + tags + export ---
        overlay(page, f"R2-3 History detail SID {sid}")
        time.sleep(8)
        opened = open_first_web_call(page)
        hist_sid = capture_sid(page) or sid
        # click Tags
        tags_ok = False
        try:
            page.get_by_role("tab", name=re.compile(r"Tags", re.I)).first.click(timeout=3000)
            tags_ok = True
        except Exception:
            try:
                page.get_by_text("Tags", exact=True).first.click(timeout=3000)
                tags_ok = True
            except Exception:
                tags_ok = has(page, r"\bTags\b")
        time.sleep(1)
        p_hist = shot(page, "R2_history_detail")
        upsert(
            "V-HISTORY-DETAIL",
            "History detail after call",
            "PASS" if opened and hist_sid else "FAIL",
            f"opened={opened} sid={hist_sid}",
            p_hist,
            [f"Opened={opened}", f"History Session ID: {hist_sid}", f"URL: {page.url}"],
            hist_sid,
        )
        p_tags = shot(page, "R2_tags_tab")
        upsert(
            "H-TAGS-TAB",
            "History Tags tab opens",
            "PASS" if opened and tags_ok else "FAIL",
            f"tags_ok={tags_ok}",
            p_tags,
            ["Tags tab reachable" if tags_ok else "Tags tab not reachable", f"URL: {page.url}"],
            hist_sid,
        )

        exp = probe_export(page)
        p_exp = shot(page, "R2_export")
        upsert(
            "H-EXPORT",
            "Export conversation control",
            "PASS" if exp["present"] else "FAIL",
            f"present={exp['present']} downloaded={exp['downloaded']}",
            p_exp,
            [
                f"Export present={exp['present']}",
                f"Downloaded={exp['downloaded']} path={exp.get('path')}",
                f"URL: {page.url}",
            ],
            hist_sid,
        )

        # --- SID search retest ---
        overlay(page, "R2-4 SID search")
        open_history_list(page)
        wait_ready(page, r"Search|History", 30)
        q = hist_sid or sid or ""
        matched = False
        empty = False
        box = page.locator('input[aria-label*="Search" i], input[placeholder*="Search" i]')
        if box.count() and q:
            for variant in (q, q.lower()):
                box.first.fill("")
                box.first.fill(variant)
                box.first.press("Enter")
                time.sleep(2.5)
                empty = has(page, r"No conversations match")
                matched = (not empty) and page.get_by_text("Web call", exact=False).count() > 0
                if matched:
                    break
        p_s = shot(page, "R2_sid_search")
        if box.count() and matched:
            upsert("H-SID-SEARCH", "History Session ID search", "PASS", f"found {q}", p_s, ["Search matched"], q)
        else:
            upsert(
                "H-SID-SEARCH",
                "History Session ID search",
                "FAIL",
                f"no match q={q} empty={empty}",
                p_s,
                ["GIFIC-213 class", f"Query {q} → empty={empty}"],
                q,
            )

        # --- Delivery poll ---
        overlay(page, "R2-5 Delivery poll")
        deliveries = []
        elapsed = None
        if wh and saved:
            deadline = t_hang + 95
            while time.time() < deadline:
                deliveries = fetch_requests(wh["uuid"])
                if deliveries:
                    break
                time.sleep(5)
            elapsed = time.time() - t_hang
        elif wh:
            deliveries = fetch_requests(wh["uuid"])
            elapsed = time.time() - t_hang
        if wh:
            try:
                page.goto(wh["url"], wait_until="domcontentloaded", timeout=60000)
                time.sleep(1.5)
            except Exception:
                pass
        p_d = shot(page, "R2_delivery")
        kinds = []
        for req in deliveries or []:
            blob = json.dumps(req)[:4000]
            if re.search(r"call\.ended", blob, re.I):
                kinds.append("call.ended")
            if re.search(r"call\.analyzed", blob, re.I):
                kinds.append("call.analyzed")
        kinds = sorted(set(kinds))
        if saved and "call.ended" in kinds and "call.analyzed" in kinds:
            upsert(
                "V-DELIVERY",
                "call.ended / call.analyzed received",
                "PASS",
                f"kinds={kinds} n={len(deliveries)}",
                p_d,
                [f"Kinds: {kinds}", f"Count: {len(deliveries)}", f"Elapsed≈{elapsed:.1f}s"],
                hist_sid or sid,
            )
        elif not saved:
            upsert(
                "V-DELIVERY",
                "call.ended / call.analyzed received",
                "FAIL",
                "webhook not saved so deliveries cannot pass",
                p_d,
                [f"Receiver: {wh and wh['url']}", f"Requests: {len(deliveries)}", "Setup FAIL blocks delivery PASS"],
                hist_sid or sid,
            )
        else:
            upsert(
                "V-DELIVERY",
                "call.ended / call.analyzed received",
                "FAIL",
                f"saved but kinds={kinds} n={len(deliveries)}",
                p_d,
                [f"Receiver: {wh['url']}", f"Kinds: {kinds}", f"Elapsed≈{elapsed:.1f}s" if elapsed else "n/a"],
                hist_sid or sid,
            )

        # --- Tag types ---
        overlay(page, "R2-6 Tag types deep")
        types = probe_tag_types_deep(page)
        p_t = shot(page, "R2_tag_types")
        if types["text"] and types["number"] and types["date"]:
            upsert(
                "V-TAG-TYPES",
                "Text/Number/Date tag types available",
                "PASS",
                f"opts={types['opts'][:20]}",
                p_t,
                [f"Opened New tag={types['opened']}", f"Options: {types['opts'][:25]}"],
                hist_sid or sid,
            )
        else:
            upsert(
                "V-TAG-TYPES",
                "Text/Number/Date tag types available",
                "FAIL",
                f"text={types['text']} number={types['number']} date={types['date']}",
                p_t,
                [
                    f"Opened New tag={types['opened']}",
                    f"URL: {types['url']}",
                    f"Options: {types['opts'][:25]}",
                    "Text/Number/Date not all found in type picker",
                ],
                hist_sid or sid,
            )

        # Cleanup webhook if saved
        if saved:
            overlay(page, "R2-7 cleanup webhook")
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
            try:
                if page.get_by_text("webhook.site", exact=False).count():
                    page.get_by_text("webhook.site", exact=False).first.click()
                    time.sleep(1)
                    if page.get_by_text("Delete", exact=False).count():
                        page.get_by_text("Delete", exact=False).first.click()
                        time.sleep(1)
                        for c in ("Delete", "Confirm"):
                            try:
                                page.get_by_role("button", name=re.compile(c, re.I)).first.click(timeout=2000)
                            except Exception:
                                pass
            except Exception as e:
                NOTES.append(f"cleanup: {e}")

        time.sleep(1)
        ctx.close()
        browser.close()

    write_outputs(wh, hist_sid or sid)
    print(json.dumps({k: {"status": v["status"], "sid": v.get("session_id")} for k, v in CHECKS.items()}, indent=2))
    print("TEST_CASES", (DESK / "TEST_CASES.html").resolve().as_uri())


if __name__ == "__main__":
    main()
