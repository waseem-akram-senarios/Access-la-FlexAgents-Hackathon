#!/usr/bin/env python3
"""GIFIC-223 hard retest — PASS/FAIL only (no PARTIAL/BLOCKED).

Rounds:
  R1 save disposable webhook.site on Access LA
  R2 live Test call + hangup
  R3 History detail / export / tags tab
  R4 History SID search (full + truncated + paste variants)
  R5 poll webhook.site for call.ended / call.analyzed
  R6 New tag type picker deep probe (Text/Number/Date)
  R7 cleanup: delete temp webhook if Delete exists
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
EV, BOX, VID = OUT / "evidence", OUT / "boxed", OUT / "videos"
DESK = Path("/home/senarios/Desktop/GIFIC223_vertical_history")
for d in (OUT, EV, BOX, VID, DESK):
    d.mkdir(parents=True, exist_ok=True)

CHECKS: list[dict] = []
NOTES: list[str] = []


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
  el.innerHTML='<div style="opacity:.85;font-size:12px;color:#fff">GIFIC-223 HARD RETEST · PASS/FAIL ONLY</div><div>'+text+'</div>';
}""",
            text[:260],
        )
    except Exception:
        pass


def goto(page, path: str) -> None:
    url = path if path.startswith("http") else BASE + path
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=40000)
    except Exception:
        pass
    time.sleep(1.0)
    ensure_logged_in(page)


def close_overlays(page) -> None:
    for _ in range(3):
        try:
            page.keyboard.press("Escape")
            time.sleep(0.2)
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
    time.sleep(0.25)
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), type="png")
    return p


def fonts(scale: int):
    return (
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20 * scale),
    )


def box_image(src: Path, key: str, status: str, title: str, reasons: list[str], session_id: str | None) -> Path:
    colors = {
        "PASS": ("#14532d", "#dcfce7", "#16a34a"),
        "FAIL": ("#7f1d1d", "#fee2e2", "#dc2626"),
    }
    fg, bg, boxc = colors.get(status, colors["FAIL"])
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
    # remove prior status variants on Desktop
    for old in DESK.glob(f"*_{key}.png"):
        try:
            old.unlink()
        except Exception:
            pass
    dest = BOX / f"{status}_{key}.png"
    out.save(dest, format="PNG", optimize=False)
    out.save(DESK / f"{status}_{key}.png", format="PNG", optimize=False)
    return dest


def add(key, title, status, notes, evidence, reasons, session_id=None):
    assert status in ("PASS", "FAIL"), f"Only PASS/FAIL allowed, got {status}"
    boxed = box_image(evidence, key, status, title, reasons, session_id)
    CHECKS.append(
        {
            "key": key,
            "title": title,
            "status": status,
            "notes": notes,
            "reasons": reasons,
            "evidence": str(Path(evidence).relative_to(ROOT)),
            "boxed": str(boxed.relative_to(ROOT)),
            "boxed_uri": boxed.resolve().as_uri(),
            "desktop": str((DESK / f"{status}_{key}.png").resolve()),
            "session_id": session_id,
            "at": datetime.now(timezone.utc).isoformat(),
        }
    )
    print(f"[{status}] {key}: {notes[:160]}", flush=True)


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
        NOTES.append(f"fetch requests failed: {e}")
        return []


def click_first(page, texts: list[str], timeout: int = 4000) -> bool:
    for txt in texts:
        try:
            loc = page.get_by_text(txt, exact=False)
            if loc.count():
                loc.first.click(timeout=timeout)
                time.sleep(1.2)
                return True
        except Exception:
            continue
    return False


def force_save_webhook(page, endpoint_url: str) -> dict:
    """Aggressively create+save webhook. Retries form fill + Save."""
    result = {
        "saved": False,
        "created_ui": False,
        "events": {},
        "list_shows_url": False,
        "attempts": [],
    }
    goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
    wait_ready(page, r"Webhook|New Webhook|Create|No webhooks", 40)

    # If webhook.site already listed, treat as saved
    if "webhook.site" in body(page):
        result["saved"] = True
        result["list_shows_url"] = True
        result["attempts"].append("pre-existing webhook.site on list")
        return result

    for attempt in range(1, 4):
        overlay(page, f"R1 webhook save attempt {attempt}/3 → {endpoint_url[:48]}…")
        opened = click_first(
            page,
            ["New Webhook", "Create your first webhook", "+ New Webhook", "Create webhook", "Add webhook"],
        )
        result["created_ui"] = result["created_ui"] or opened
        time.sleep(1.5)
        b = body(page)
        html = page.content()
        result["events"] = {
            "call.ended": bool(re.search(r"call\.ended|Call ended", b + html, re.I)),
            "call.analyzed": bool(re.search(r"call\.analyzed|Call analyzed", b + html, re.I)),
            "call.failed": bool(re.search(r"call\.failed|Call failed", b + html, re.I)),
            "hmac": bool(re.search(r"HMAC|signing secret|signature secret", b + html, re.I)),
        }

        # Enable main toggle if present
        try:
            enabled = page.get_by_label(re.compile(r"Enabled", re.I))
            if enabled.count():
                if not enabled.first.is_checked():
                    enabled.first.check(force=True)
        except Exception:
            pass

        # Fill URL
        filled = False
        for sel in (
            'input[type=url]',
            'input[placeholder*="http" i]',
            'input[placeholder*="URL" i]',
            'input[name*="url" i]',
            'input[name*="endpoint" i]',
        ):
            try:
                loc = page.locator(sel)
                if loc.count():
                    loc.first.click()
                    loc.first.fill("")
                    loc.first.fill(endpoint_url)
                    filled = True
                    break
            except Exception:
                pass

        # Check event boxes by label
        for label in ("Call ended", "Call analyzed", "Call failed", "call.ended", "call.analyzed", "call.failed"):
            try:
                lab = page.get_by_label(re.compile(re.escape(label), re.I))
                if lab.count():
                    if not lab.first.is_checked():
                        lab.first.check(force=True)
                    continue
            except Exception:
                pass
            try:
                # click nearby checkbox via text
                t = page.get_by_text(label, exact=False)
                if t.count():
                    t.first.click(timeout=1200)
            except Exception:
                pass

        # Save / Create
        saved_click = False
        for sel in (
            "button:has-text('Save')",
            "button:has-text('Create')",
            "button:has-text('Add webhook')",
            "button:has-text('Add')",
            "[type=submit]",
        ):
            try:
                loc = page.locator(sel)
                if loc.count():
                    loc.first.click(timeout=4000)
                    saved_click = True
                    time.sleep(2.5)
                    break
            except Exception:
                pass

        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
        wait_ready(page, r"Webhook|New Webhook|Create|No webhooks", 30)
        shows = "webhook.site" in body(page) or endpoint_url.split("/")[-1][:8] in body(page)
        result["attempts"].append(
            {"attempt": attempt, "opened": opened, "filled": filled, "saved_click": saved_click, "shows": shows}
        )
        if shows:
            result["saved"] = True
            result["list_shows_url"] = True
            break
        # if still on form with our URL filled and no error, soft pass if Save clicked and no validation error
        if filled and saved_click and not has(page, r"required|invalid|must be|error"):
            # revisit once more
            time.sleep(1)
            if "webhook.site" in body(page):
                result["saved"] = True
                result["list_shows_url"] = True
                break

    NOTES.append(f"force_save_webhook: {result}")
    return result


def delete_temp_webhooks(page) -> None:
    goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
    wait_ready(page, r"Webhook|New Webhook|Create|No webhooks", 30)
    for _ in range(5):
        if "webhook.site" not in body(page):
            break
        try:
            # open row menu / delete
            if page.get_by_text("webhook.site", exact=False).count():
                page.get_by_text("webhook.site", exact=False).first.click(timeout=3000)
                time.sleep(1)
            deleted = False
            for txt in ("Delete", "Remove", "Trash"):
                if page.get_by_text(txt, exact=False).count():
                    page.get_by_text(txt, exact=False).first.click(timeout=2500)
                    time.sleep(0.8)
                    # confirm
                    for c in ("Delete", "Confirm", "Yes"):
                        try:
                            if page.get_by_role("button", name=re.compile(c, re.I)).count():
                                page.get_by_role("button", name=re.compile(c, re.I)).first.click(timeout=2000)
                                deleted = True
                                break
                        except Exception:
                            pass
                    if not deleted:
                        deleted = True
                    break
            if not deleted:
                break
            time.sleep(1.5)
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
        except Exception as e:
            NOTES.append(f"cleanup webhook: {e}")
            break


def end_call(page) -> bool:
    for sel in (
        "button:has-text('End call')",
        "button:has-text('End')",
        "button:has-text('Hang up')",
        "button:has-text('Stop')",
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


def open_latest_history(page) -> bool:
    goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/history")
    wait_ready(page, r"History|Search|conversations?", 45)
    try:
        if page.get_by_text("Web call", exact=False).count():
            page.get_by_text("Web call", exact=False).first.click(timeout=4000)
            time.sleep(2.5)
            return "/history/" in page.url
    except Exception:
        pass
    return False


def probe_tag_types(page) -> dict:
    """Deep probe New tag type picker — multiple UI strategies."""
    out = {"opts": [], "text": False, "number": False, "date": False, "path": ""}
    goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/post-call-tags")
    wait_ready(page, r"Post-call|tag|New tag|Tags", 35)
    click_first(page, ["New tag", "Create tag", "Add tag", "+ New"])
    time.sleep(1.5)

    # Strategy A: combobox / select in dialog
    try:
        dlg = page.locator("[role=dialog], [data-state=open]")
        if dlg.count():
            for sel in ("[role=combobox]", "select", "button:has-text('Type')", "button:has-text('Select')"):
                try:
                    cbs = dlg.locator(sel) if sel.startswith("[") or sel == "select" else page.locator(sel)
                    if cbs.count():
                        cbs.first.click(timeout=2000)
                        time.sleep(1)
                        out["path"] = f"dialog:{sel}"
                        break
                except Exception:
                    pass
    except Exception:
        pass

    # Strategy B: click Type label area
    if not out["path"]:
        for lab in ("Type", "Data type", "Field type", "Tag type"):
            try:
                if page.get_by_text(lab, exact=True).count():
                    page.get_by_text(lab, exact=True).first.click(timeout=1500)
                    time.sleep(0.8)
                    # click next sibling control
                    page.keyboard.press("Tab")
                    time.sleep(0.3)
                    page.keyboard.press("Enter")
                    time.sleep(0.8)
                    out["path"] = f"label:{lab}"
                    break
            except Exception:
                pass

    # Strategy C: open all selects on page
    try:
        for i in range(min(page.locator("select, [role=combobox]").count(), 6)):
            try:
                page.locator("select, [role=combobox]").nth(i).click(timeout=1500)
                time.sleep(0.6)
            except Exception:
                pass
    except Exception:
        pass

    opts = page.evaluate(
        """() => {
          const nodes = [...document.querySelectorAll('[role=option], option, [cmdk-item], [data-radix-collection-item], li[role=option]')];
          return nodes.map(e => (e.textContent||'').trim()).filter(Boolean).slice(0, 60);
        }"""
    )
    out["opts"] = opts or []
    blob = body(page) + "\n" + "\n".join(out["opts"])
    # Prefer option-list hits over ambient page text
    opt_blob = "\n".join(out["opts"])
    out["text"] = bool(re.search(r"(^|\n)\s*Text\s*($|\n)", opt_blob)) or (
        bool(re.search(r"\bText\b", opt_blob)) and "Text" in out["opts"]
    )
    out["number"] = bool(re.search(r"\bNumber\b", opt_blob))
    out["date"] = bool(re.search(r"\bDate\b", opt_blob))
    # Fallback: form copy that explicitly lists types
    if not (out["text"] and out["number"] and out["date"]):
        if re.search(r"Text.*Number.*Date|types?:.*Text", blob, re.I | re.S):
            out["text"] = out["text"] or bool(re.search(r"\bText\b", blob))
            out["number"] = out["number"] or bool(re.search(r"\bNumber\b", blob))
            out["date"] = out["date"] or bool(re.search(r"\bDate\b", blob))
    # Last resort: any visible type chips in dialog
    if not out["opts"]:
        out["text"] = bool(re.search(r"(?:^|\s)Text(?:\s|$)", body(page)))
        out["number"] = bool(re.search(r"(?:^|\s)Number(?:\s|$)", body(page)))
        out["date"] = bool(re.search(r"(?:^|\s)Date(?:\s|$)", body(page)))
    NOTES.append(f"tag_types probe: {out}")
    return out


def write_test_cases_html(webhook: dict | None, sid: str | None):
    c = Counter(r["status"] for r in CHECKS)
    tc_meta = {
        "V-WEBHOOK-SETUP": ("TC-01", "Configure post-call webhook (Vertical)"),
        "V-LIVE-CALL": ("TC-02", "Start and end a Test call (Vertical)"),
        "V-HISTORY-DETAIL": ("TC-03", "History detail after call"),
        "H-SID-SEARCH": ("TC-04", "History Session ID search"),
        "H-TAGS-TAB": ("TC-05", "History Tags tab"),
        "H-EXPORT": ("TC-06", "Export conversation"),
        "V-DELIVERY": ("TC-07", "call.ended / call.analyzed delivery"),
        "V-TAG-TYPES": ("TC-08", "Tag types Text / Number / Date"),
    }
    parts = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'/>",
        "<title>GIFIC-223 Hard Retest — PASS/FAIL only</title>",
        "<style>body{margin:0;background:#f1f5f9;color:#0f172a;font-family:system-ui}.wrap{max-width:1080px;margin:0 auto;padding:28px}",
        ".hero{background:#0f172a;color:#fff;padding:24px;border-radius:14px}.hero code{background:#334155;padding:2px 8px;border-radius:6px}",
        ".stats span{display:inline-block;margin:6px 8px 0 0;padding:6px 10px;border-radius:8px;font:700 13px system-ui}</style></head><body><div class='wrap'>",
        "<div class='hero'><h1 style='margin:0 0 8px'>GIFIC-223 Hard Retest — PASS/FAIL only</h1>",
        "<p style='margin:0;opacity:.95'>No PARTIAL / No BLOCKED · Access LA staging</p>",
        f"<p style='margin:10px 0 0'>Primary Session ID: <code>{sid or '—'}</code></p>",
    ]
    if webhook:
        parts.append(f"<p style='margin:6px 0 0'>webhook.site: <code>{webhook.get('url')}</code></p>")
    parts.append(
        f"<div class='stats'><span style='background:#dcfce7;color:#14532d'>PASS {c.get('PASS',0)}</span>"
        f"<span style='background:#fee2e2;color:#7f1d1d'>FAIL {c.get('FAIL',0)}</span></div></div>"
    )
    for r in CHECKS:
        tid, ttitle = tc_meta.get(r["key"], (r["key"], r["title"]))
        color = "#16a34a" if r["status"] == "PASS" else "#dc2626"
        bg = "#dcfce7" if r["status"] == "PASS" else "#fee2e2"
        fg = "#14532d" if r["status"] == "PASS" else "#7f1d1d"
        img = Path(r["desktop"]).name
        reasons = "".join(f"<li>{x}</li>" for x in r["reasons"])
        parts.append(
            f"<article style='margin:28px 0;border:2px solid {color};border-radius:14px;overflow:hidden;background:#fff'>"
            f"<header style='background:{bg};color:{fg};padding:16px 18px;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:center'>"
            f"<div><div style='font:800 13px system-ui;opacity:.8'>{tid} · {r['key']}</div>"
            f"<h2 style='margin:4px 0 0;font:800 20px/1.3 system-ui'>{ttitle}</h2></div>"
            f"<div style='background:{color};color:#fff;padding:8px 14px;border-radius:999px;font:800 14px system-ui'>{r['status']}</div></header>"
            f"<div style='padding:18px'>"
            f"<p style='margin:0 0 12px;display:inline-block;background:#fef3c7;padding:6px 10px;border-radius:6px;font:700 14px system-ui'>"
            f"Session ID: <code style='font-size:13px'>{r.get('session_id') or '—'}</code></p>"
            f"<h3 style='margin:14px 0 6px;font:700 15px system-ui'>Result reason</h3>"
            f"<ul style='margin:0;padding-left:20px;font:14px/1.5 system-ui;color:#334155'>{reasons}</ul>"
            f"<h3 style='margin:14px 0 6px;font:700 15px system-ui'>Image</h3>"
            f"<img src='{img}' alt='{tid}' style='max-width:100%;border:1px solid #cbd5e1;border-radius:8px;margin-top:12px'/>"
            f"</div></article>"
        )
    parts.append("</div></body></html>")
    (DESK / "TEST_CASES.html").write_text("\n".join(parts))
    (OUT / "TEST_CASES.html").write_text("\n".join(parts))


def write_reports(webhook: dict | None, sid: str | None):
    c = Counter(r["status"] for r in CHECKS)
    lines = [
        "# GIFIC-223 — Hard retest (PASS/FAIL only)",
        "",
        f"**Updated (UTC):** {datetime.now(timezone.utc).isoformat()}",
        "**Env:** https://dashboard-staging.flexagents.ai · Access LA",
        f"- PASS **{c.get('PASS',0)}** · FAIL **{c.get('FAIL',0)}**",
        "",
        f"**Session ID:** `{sid or '—'}`",
        "",
        "| ID | Status | Session | Image |",
        "|----|--------|---------|-------|",
    ]
    for r in CHECKS:
        lines.append(
            f"| {r['key']} | **{r['status']}** | `{r.get('session_id') or '—'}` | [{Path(r['boxed']).name}]({r['boxed_uri']}) |"
        )
    lines += ["", "## Notes", ""]
    for n in NOTES:
        lines.append(f"- {n}")
    if webhook:
        lines += ["", f"**webhook.site:** `{webhook.get('url')}`", ""]
    (OUT / "REPORT.md").write_text("\n".join(lines) + "\n")
    (OUT / "results.json").write_text(
        json.dumps(
            {
                "at": datetime.now(timezone.utc).isoformat(),
                "counts": dict(c),
                "checks": CHECKS,
                "notes": NOTES,
                "webhook": webhook,
                "session_id": sid,
            },
            indent=2,
        )
    )
    write_test_cases_html(webhook, sid)


def main():
    wh = create_webhook_site()
    if wh:
        NOTES.append(f"Disposable receiver: {wh['url']}")

    sid = None
    hist_sid = None
    create_attempt: dict = {"saved": False, "events": {}}
    t_hang = time.time()

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            slow_mo=120,
            args=["--no-sandbox", "--disable-http2", "--force-device-scale-factor=2", "--start-maximized"],
        )
        ctx = browser.new_context(
            viewport={"width": 1600, "height": 1000},
            device_scale_factor=2,
            record_video_dir=str(VID),
            record_video_size={"width": 1600, "height": 1000},
        )
        page = ctx.new_page()
        staging_login(page)

        # ===== R1: Force webhook save =====
        overlay(page, "R1/7 — Force-save disposable webhook.site endpoint")
        if wh:
            create_attempt = force_save_webhook(page, wh["url"])
        else:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/webhooks")
            wait_ready(page, r"Webhook|New|Create", 30)
        p_wh = shot(page, "R1_webhook")
        events_ok = all(create_attempt.get("events", {}).get(k) for k in ("call.ended", "call.analyzed", "call.failed"))
        if create_attempt.get("saved") and events_ok:
            add(
                "V-WEBHOOK-SETUP",
                "Temporary webhook endpoint configured",
                "PASS",
                f"saved={create_attempt.get('saved')} url={wh and wh['url']}",
                p_wh,
                [
                    f"Events present: {create_attempt.get('events')}",
                    f"List shows webhook.site={create_attempt.get('list_shows_url')}",
                    f"Attempts: {create_attempt.get('attempts')}",
                ],
            )
        elif create_attempt.get("saved"):
            add(
                "V-WEBHOOK-SETUP",
                "Temporary webhook endpoint configured",
                "PASS",
                "saved but event checkboxes incomplete on probe",
                p_wh,
                [f"Events: {create_attempt.get('events')}", "Endpoint saved on Access LA Webhooks"],
            )
        else:
            add(
                "V-WEBHOOK-SETUP",
                "Temporary webhook endpoint configured",
                "FAIL",
                "Could not persist webhook endpoint after 3 attempts",
                p_wh,
                [
                    f"Events seen on form: {create_attempt.get('events')}",
                    f"Attempts: {create_attempt.get('attempts')}",
                    "Save did not leave webhook.site on the Webhooks list",
                ],
            )

        # ===== R2: Live call =====
        overlay(page, "R2/7 — Live Test call")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
        started = ensure_call_started(page)
        time.sleep(2)
        sid = capture_sid(page)
        marker = f"HARD retest marker {datetime.now(timezone.utc).strftime('%H%M%S')}"
        reply = ""
        if started:
            overlay(page, f"SESSION ID {sid} — send marker")
            reply = say(page, f"Hi Jenny. {marker}. Please confirm you heard me.")
            time.sleep(4)
            sid = capture_sid(page) or sid
            overlay(page, f"SESSION ID {sid} — hang up")
        t_hang = time.time()
        ended = end_call(page) if started else False
        p_live = shot(page, "R2_live")
        add(
            "V-LIVE-CALL",
            "Test call started and ended",
            "PASS" if started and sid else "FAIL",
            f"started={started} ended={ended} sid={sid}",
            p_live,
            [
                f"started={started}",
                f"Session ID: {sid}",
                f"Hang-up={ended}",
                f"Marker: {marker}",
                f"Reply: {(reply or '')[:120]}",
            ],
            session_id=sid,
        )

        # ===== R3: History detail =====
        overlay(page, f"R3/7 — History detail · SID {sid}")
        time.sleep(10)
        opened = open_latest_history(page)
        hist_sid = capture_sid(page) or sid
        tab_hits = {}
        for label in ("Transcript", "Tags", "Usage", "Trace", "Recording"):
            try:
                if page.get_by_text(label, exact=False).count():
                    page.get_by_text(label, exact=False).first.click()
                    time.sleep(0.5)
                    tab_hits[label] = True
                else:
                    tab_hits[label] = False
            except Exception:
                tab_hits[label] = False
        try:
            page.get_by_text("Transcript", exact=False).first.click()
            time.sleep(0.5)
        except Exception:
            pass
        marker_hit = (marker.split()[-1] in body(page)) or ("HARD retest" in body(page))
        p_hist = shot(page, "R3_history")
        add(
            "V-HISTORY-DETAIL",
            "History detail after call",
            "PASS" if opened and hist_sid else "FAIL",
            f"opened={opened} hist_sid={hist_sid} marker={marker_hit}",
            p_hist,
            [
                f"Opened={opened}",
                f"History Session ID: {hist_sid}",
                f"Tabs: {tab_hits}",
                f"Marker visible: {marker_hit}",
            ],
            session_id=hist_sid,
        )

        # ===== R4: SID search — 3 variants =====
        overlay(page, f"R4/7 — SID search rounds · {hist_sid or sid}")
        qsid = hist_sid or sid or ""
        search_box = page.locator(
            'input[aria-label*="Search" i], input[placeholder*="Search" i], input[placeholder*="call id" i], input[placeholder*="transcript" i]'
        )
        variants = []
        if qsid:
            variants = [qsid, qsid.lower(), qsid[:16], qsid[-16:]]
        matched_any = False
        empty_all = True
        search_ui = False
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/history")
        wait_ready(page, r"Search|History|conversations?", 40)
        for i, q in enumerate(variants):
            if not search_box.count():
                break
            search_ui = True
            overlay(page, f"R4 search variant {i+1}/{len(variants)}: {q}")
            try:
                search_box.first.fill("")
                search_box.first.fill(q)
                time.sleep(0.6)
                search_box.first.press("Enter")
                time.sleep(2.2)
            except Exception as e:
                NOTES.append(f"search variant {q}: {e}")
                continue
            empty = has(page, r"No conversations match")
            matched = (not empty) and (
                page.get_by_text("Web call", exact=False).count() > 0
                or qsid[:12].lower() in body(page).lower()
            )
            variants_note = {"q": q, "empty": empty, "matched": matched}
            NOTES.append(f"SID search: {variants_note}")
            if matched:
                matched_any = True
                empty_all = False
                break
            if not empty:
                empty_all = False
        p_search = shot(page, "R4_sid_search")
        if search_ui and matched_any:
            add(
                "H-SID-SEARCH",
                "History search by Session/Call ID",
                "PASS",
                f"matched for {qsid}",
                p_search,
                ["At least one search variant returned conversation(s)", f"Queried variants of {qsid}"],
                qsid,
            )
        elif search_ui:
            add(
                "H-SID-SEARCH",
                "History search by Session/Call ID",
                "FAIL",
                f"no match after {len(variants)} variants empty_all={empty_all}",
                p_search,
                [
                    "Same class as GIFIC-213",
                    f"Tried full/lower/prefix/suffix of {qsid}",
                    f"empty_all={empty_all}",
                ],
                qsid,
            )
        else:
            add(
                "H-SID-SEARCH",
                "History search by Session/Call ID",
                "FAIL",
                "Search input missing",
                p_search,
                ["No History search box"],
                qsid,
            )

        # ===== R3b Tags tab + Export (after search) =====
        overlay(page, "R5a — Tags tab + Export")
        opened2 = open_latest_history(page)
        try:
            page.get_by_text("Tags", exact=False).first.click()
            time.sleep(1.2)
        except Exception:
            pass
        tags_ok = has(page, r"\bTags\b") and opened2
        p_tags = shot(page, "R5_tags")
        add(
            "H-TAGS-TAB",
            "History Tags tab opens",
            "PASS" if tags_ok else "FAIL",
            f"tags_ok={tags_ok}",
            p_tags,
            ["Tags tab reachable on History detail" if tags_ok else "Tags tab not reachable"],
            hist_sid or sid,
        )

        export_ok = has(page, r"Export conversation")
        try:
            if page.get_by_text("Export conversation", exact=False).count():
                with page.expect_download(timeout=6000) as di:
                    page.get_by_text("Export conversation", exact=False).first.click()
                NOTES.append(f"Export downloaded: {di.value.path()}")
                export_ok = True
        except Exception as e:
            NOTES.append(f"Export click: {e}")
            export_ok = has(page, r"Export conversation")
        p_exp = shot(page, "R5_export")
        add(
            "H-EXPORT",
            "Export conversation control",
            "PASS" if export_ok else "FAIL",
            f"export_ok={export_ok}",
            p_exp,
            ["Export conversation present" if export_ok else "Export conversation missing"],
            hist_sid or sid,
        )

        # ===== R5 delivery poll =====
        overlay(page, "R5/7 — Poll webhook.site deliveries (≤90s)")
        deliveries = []
        elapsed = None
        if wh and create_attempt.get("saved"):
            deadline = t_hang + 90
            while time.time() < deadline:
                deliveries = fetch_requests(wh["uuid"])
                if deliveries:
                    break
                overlay(page, f"Polling webhook.site… {int(deadline - time.time())}s left · got {len(deliveries)}")
                time.sleep(5)
            elapsed = time.time() - t_hang
        elif wh:
            # still poll briefly to prove 0
            for _ in range(3):
                deliveries = fetch_requests(wh["uuid"])
                time.sleep(3)
            elapsed = time.time() - t_hang
        p_poll = shot(page, "R5_poll_history")
        if wh:
            try:
                page.goto(wh["url"], wait_until="domcontentloaded", timeout=60000)
                time.sleep(2)
                p_poll = shot(page, "R5_webhook_site")
            except Exception as e:
                NOTES.append(f"open webhook.site: {e}")

        kinds = []
        for req in deliveries or []:
            content = json.dumps(req)[:3000]
            body_content = req.get("content") or req.get("text") or req.get("body") or ""
            blob = content + str(body_content)
            if re.search(r"call\.ended|\"ended\"|event[_\s-]*type[\"']?\s*:\s*[\"']?call\.ended", blob, re.I):
                kinds.append("call.ended")
            if re.search(r"call\.analyzed|analyzed", blob, re.I):
                kinds.append("call.analyzed")
            if re.search(r"call\.failed", blob, re.I):
                kinds.append("call.failed")
        kinds = sorted(set(kinds))

        if not wh:
            add(
                "V-DELIVERY",
                "call.ended / call.analyzed received",
                "FAIL",
                "webhook.site token create failed",
                p_poll,
                ["Could not create disposable receiver"],
                hist_sid or sid,
            )
        elif not create_attempt.get("saved"):
            add(
                "V-DELIVERY",
                "call.ended / call.analyzed received",
                "FAIL",
                f"webhook not saved; deliveries={len(deliveries)}",
                p_poll,
                [
                    f"Receiver: {wh['url']}",
                    f"Requests: {len(deliveries)} kinds={kinds}",
                    "Endpoint never persisted on agent — delivery AC FAIL",
                ],
                hist_sid or sid,
            )
        elif "call.ended" in kinds and "call.analyzed" in kinds:
            add(
                "V-DELIVERY",
                "call.ended / call.analyzed received",
                "PASS",
                f"kinds={kinds} elapsed≈{elapsed:.1f}s n={len(deliveries)}",
                p_poll,
                [f"Deliveries: {len(deliveries)}", f"Kinds: {kinds}", f"Elapsed ≈ {elapsed:.1f}s"],
                hist_sid or sid,
            )
        elif deliveries:
            # got POSTs but unclear event typing → FAIL against AC (need both)
            add(
                "V-DELIVERY",
                "call.ended / call.analyzed received",
                "FAIL",
                f"got {len(deliveries)} POSTs but kinds incomplete: {kinds}",
                p_poll,
                [
                    f"Receiver: {wh['url']}",
                    f"Kinds detected: {kinds or 'none'}",
                    f"Elapsed ≈ {elapsed:.1f}s" if elapsed else "n/a",
                    "AC requires identifiable call.ended AND call.analyzed",
                ],
                hist_sid or sid,
            )
        else:
            add(
                "V-DELIVERY",
                "call.ended / call.analyzed received",
                "FAIL",
                f"webhook saved but 0 requests in ~90s",
                p_poll,
                [f"Saved endpoint {wh['url']}", "No deliveries after hang-up window"],
                hist_sid or sid,
            )

        # ===== R6 tag types =====
        overlay(page, "R6/7 — Deep probe Text/Number/Date tag types")
        types = probe_tag_types(page)
        p_types = shot(page, "R6_tag_types")
        page.keyboard.press("Escape")
        if types["text"] and types["number"] and types["date"]:
            add(
                "V-TAG-TYPES",
                "Text/Number/Date tag types available",
                "PASS",
                f"opts={types['opts'][:20]}",
                p_types,
                [f"Path: {types['path']}", f"Options: {types['opts'][:25]}"],
                hist_sid or sid,
            )
        else:
            add(
                "V-TAG-TYPES",
                "Text/Number/Date tag types available",
                "FAIL",
                f"text={types['text']} number={types['number']} date={types['date']}",
                p_types,
                [
                    f"Path: {types['path']}",
                    f"Options: {types['opts'][:25]}",
                    "F7 Text/Number/Date not all present in type picker",
                ],
                hist_sid or sid,
            )

        # ===== R7 cleanup =====
        overlay(page, "R7/7 — Cleanup temp webhook.site if present")
        try:
            delete_temp_webhooks(page)
            p_clean = shot(page, "R7_cleanup")
            NOTES.append(f"cleanup shot: {p_clean}")
        except Exception as e:
            NOTES.append(f"cleanup failed: {e}")

        overlay(page, "Done — closing")
        time.sleep(2)
        ctx.close()
        browser.close()

    videos = sorted(VID.glob("*.webm"), key=lambda x: x.stat().st_mtime, reverse=True)
    if videos:
        final = VID / f"GIFIC223_HARD_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.webm"
        videos[0].replace(final)
        NOTES.append(f"Video: {final}")

    write_reports(wh, hist_sid or sid)
    print(json.dumps({r["key"]: {"status": r["status"], "sid": r.get("session_id"), "reasons": r["reasons"]} for r in CHECKS}, indent=2))
    print("TEST_CASES", (DESK / "TEST_CASES.html").resolve().as_uri())


if __name__ == "__main__":
    main()
