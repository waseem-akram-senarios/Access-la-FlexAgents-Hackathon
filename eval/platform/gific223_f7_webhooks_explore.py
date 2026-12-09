#!/usr/bin/env python3
"""GIFIC-223 / GIFIC-216 F7 — Post-call webhooks & data fields exploratory staging test.

Non-destructive where possible. Uses webhook.site for receiver probes when configuring
a temporary org webhook is available. Produces checklist PASS/FAIL/BLOCKED + sharp images + SIDs.
"""
from __future__ import annotations

import json
import re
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
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gific152_multilingual import ensure_call_started, say  # noqa: E402
from gific214_playwright_live import ensure_logged_in, staging_login  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
AL_ORG = "6aa1562861347fe1a3087d63"
AL_AGENT = "6af703a01d07b8f78656fe4f"
BW_ORG = "6af96a0fbdbf32a95ff4651b"
BW_TEST = "6b129b3c5d0192db49f43277"
BW_REGENCY = "6af97679bdbf32a95ff46702"

OUT = ROOT / "eval/reports/gific223_f7_webhooks"
EV, BOX, VID = OUT / "evidence", OUT / "boxed", OUT / "videos"
for d in (OUT, EV, BOX, VID):
    d.mkdir(parents=True, exist_ok=True)

CHECKS: list[dict] = []
OBSERVATIONS: list[str] = []


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def has(page, pat: str) -> bool:
    return bool(re.search(pat, body(page), re.I))


def overlay(page, text: str, ticket: str = "GIFIC-223") -> None:
    try:
        page.evaluate(
            """({text,ticket})=>{
  let el=document.getElementById('qa-live');
  if(!el){el=document.createElement('div');el.id='qa-live';
    el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#0f172a;color:#fff;padding:12px 16px;font:700 15px Arial;border-bottom:4px solid #38bdf8';
    document.body.appendChild(el);}
  el.innerHTML=`<div style="opacity:.85;font-size:12px">${ticket}</div><div>${text}</div>`;
}""",
            {"text": text[:240], "ticket": ticket},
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
    page.screenshot(path=str(p), type="png")
    return p


def fonts(scale: int):
    return (
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14 * scale),
        ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20 * scale),
    )


def box_image(src: Path, key: str, status: str, title: str, reasons: list[str], session_id: str | None = None) -> Path:
    colors = {
        "PASS": ("#14532d", "#dcfce7", "#16a34a"),
        "FAIL": ("#7f1d1d", "#fee2e2", "#dc2626"),
        "BLOCKED": ("#1e3a5f", "#dbeafe", "#2563eb"),
        "PARTIAL": ("#713f12", "#fef3c7", "#ca8a04"),
    }
    fg, bg, boxc = colors.get(status, colors["BLOCKED"])
    img = Image.open(src).convert("RGB") if src and src.exists() else Image.new("RGB", (1600, 1000), (248, 250, 252))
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
    dest = BOX / f"{status}_{key}.png"
    out.save(dest, format="PNG", optimize=False)
    return dest


def add_check(key: str, title: str, status: str, notes: str, evidence: Path | None = None, session_id: str | None = None, reasons: list[str] | None = None):
    reasons = reasons or [notes]
    boxed = None
    if evidence:
        boxed = box_image(evidence, key, status, title, reasons, session_id)
    row = {
        "key": key,
        "title": title,
        "status": status,
        "notes": notes,
        "reasons": reasons,
        "evidence": str(evidence.relative_to(ROOT)) if evidence else None,
        "boxed": str(boxed.relative_to(ROOT)) if boxed else None,
        "boxed_uri": boxed.resolve().as_uri() if boxed else None,
        "session_id": session_id,
        "at": datetime.now(timezone.utc).isoformat(),
    }
    CHECKS.append(row)
    print(f"[{status}] {key}: {notes[:140]}", flush=True)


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
        uuid = data.get("uuid")
        return {
            "uuid": uuid,
            "url": f"https://webhook.site/{uuid}",
            "requests_api": f"https://webhook.site/token/{uuid}/requests?sorting=newest",
        }
    except Exception as e:
        OBSERVATIONS.append(f"webhook.site token create failed: {e}")
        return None


def fetch_webhook_requests(token_uuid: str, limit: int = 20) -> list[dict]:
    try:
        url = f"https://webhook.site/token/{token_uuid}/requests?sorting=newest&per_page={limit}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
        return data.get("data") or data if isinstance(data, list) else (data.get("data") or [])
    except Exception as e:
        OBSERVATIONS.append(f"fetch webhook requests failed: {e}")
        return []


def write_report(webhook_info: dict | None) -> None:
    from collections import Counter

    c = Counter(r["status"] for r in CHECKS)
    lines = [
        "# GIFIC-223 / GIFIC-216 F7 — Post-call webhooks & data fields",
        "",
        f"**Updated (UTC):** {datetime.now(timezone.utc).isoformat()}",
        "**Environment:** https://dashboard-staging.flexagents.ai",
        "**Tickets:** GIFIC-216 (epic System Wide Testing 2) · GIFIC-223 (F7 exploratory)",
        "",
        f"- PASS: **{c.get('PASS',0)}** · FAIL: **{c.get('FAIL',0)}** · BLOCKED: **{c.get('BLOCKED',0)}** · PARTIAL: **{c.get('PARTIAL',0)}**",
        "",
        "## Must-confirm checklist",
        "",
        "| ID | Check | Status | Session ID | Notes | Image |",
        "|----|-------|--------|------------|-------|-------|",
    ]
    for r in CHECKS:
        img = f"[{Path(r['boxed']).name}]({r['boxed_uri']})" if r.get("boxed_uri") else "—"
        lines.append(
            f"| {r['key']} | {r['title'][:55]} | **{r['status']}** | `{r.get('session_id') or '—'}` | {(r.get('notes') or '').replace('|','/')[:70]} | {img} |"
        )
    lines += ["", "## Observations", ""]
    for o in OBSERVATIONS:
        lines.append(f"- {o}")
    if webhook_info:
        lines += ["", "## Webhook receiver used", "", f"- URL: `{webhook_info.get('url')}`", f"- Token: `{webhook_info.get('uuid')}`", ""]
    lines += [
        "",
        "## Note on Jira 'manual / no AI' sign-off",
        "",
        "This run is an **automated staging probe** with evidence for engineering. Formal GIFIC-223 SUMMARY/sign-off that requires hand-only testing should still be done by a human per the ticket ground rules.",
        "",
        "## Per-check detail",
        "",
    ]
    for r in CHECKS:
        lines += [f"### {r['key']} — **{r['status']}**", "", f"**{r['title']}**", ""]
        for reason in r.get("reasons") or []:
            lines.append(f"- {reason}")
        if r.get("boxed_uri"):
            lines += ["", f"**Image:** [{Path(r['boxed']).name}]({r['boxed_uri']})", ""]
        else:
            lines.append("")
    (OUT / "REPORT.md").write_text("\n".join(lines) + "\n")
    (OUT / "results.json").write_text(
        json.dumps(
            {
                "at": datetime.now(timezone.utc).isoformat(),
                "counts": dict(c),
                "checks": CHECKS,
                "observations": OBSERVATIONS,
                "webhook": webhook_info,
            },
            indent=2,
        )
    )


def main() -> None:
    webhook_info = create_webhook_site()
    if webhook_info:
        OBSERVATIONS.append(f"Created disposable receiver: {webhook_info['url']}")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            slow_mo=180,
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

        # ========== A. Organization › Webhooks screen ==========
        overlay(page, "Explore Organization › Webhooks screen")
        goto(page, f"/organization/{AL_ORG}")
        wait_ready(page, r"Agents|Overview|Members|Active", 40)
        webhooks_nav = has(page, r"\bWebhooks\b")
        # try sidebar / links
        found_webhooks_page = False
        webhook_url_field = False
        signing_key = False
        delivery_log = False
        for label in ("Webhooks", "Integrations", "Developers", "Settings"):
            try:
                if page.get_by_text(label, exact=False).count():
                    page.get_by_text(label, exact=False).first.click()
                    time.sleep(1.5)
                    if has(page, r"Webhook|Signing|HMAC|call\.ended|Endpoint"):
                        found_webhooks_page = True
                        break
            except Exception:
                pass
        # direct routes
        for route in (
            f"/organization/{AL_ORG}/webhooks",
            f"/organization/{AL_ORG}/settings/webhooks",
            f"/organization/{AL_ORG}/integrations/webhooks",
            f"/organization/{AL_ORG}/developers/webhooks",
        ):
            goto(page, route)
            time.sleep(1.5)
            b = body(page)
            if re.search(r"webhook|Signing key|HMAC|call\.ended|Delivery", b, re.I) and "Page not found" not in b and "404" not in b:
                found_webhooks_page = True
                webhooks_nav = True
                webhook_url_field = bool(re.search(r"endpoint|URL|https://", b, re.I))
                signing_key = bool(re.search(r"signing|secret|HMAC|signature", b, re.I))
                delivery_log = bool(re.search(r"delivery|log|resend|retry", b, re.I))
                OBSERVATIONS.append(f"Webhooks route hit: {route}")
                break
        p_wh = shot(page, "01_org_webhooks")
        if found_webhooks_page:
            add_check(
                "UI-WEBHOOKS",
                "Organization › Webhooks screen exists",
                "PASS",
                f"webhooks_page={found_webhooks_page} url_field={webhook_url_field} signing={signing_key} log={delivery_log}",
                p_wh,
                reasons=[
                    f"Webhooks UI found on staging: nav={webhooks_nav}",
                    f"Endpoint/URL field signals: {webhook_url_field}",
                    f"Signing/HMAC signals: {signing_key}",
                    f"Delivery log / resend signals: {delivery_log}",
                ],
            )
        else:
            add_check(
                "UI-WEBHOOKS",
                "Organization › Webhooks screen exists",
                "FAIL",
                "No Organization › Webhooks screen found on staging after nav+route probe",
                p_wh,
                reasons=[
                    "Ticket expects new screen: Organization › Webhooks",
                    "Tried Overview nav labels + /webhooks routes — not found / not shipped",
                    "Blocks most delivery ACs until UI exists",
                ],
            )

        # ========== B. Post-call tags: text / number / date ==========
        overlay(page, "Explore Post-call tags answer types (text/number/date)")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/post-call-tags")
        wait_ready(page, r"tag|Post-call|Tag|Yes/No|Choice|Score|Add", 40)
        # alternate routes if tags page weak
        if "Page not found" in body(page) or not has(page, r"tag|Tag|Post-call"):
            for route in (
                f"/organization/{AL_ORG}/agent/{AL_AGENT}/tags",
                f"/organization/{AL_ORG}/agent/{AL_AGENT}/post-call-tagging",
                f"/organization/{AL_ORG}/agent/{AL_AGENT}/basic-info",
            ):
                goto(page, route)
                time.sleep(1)
                if has(page, r"Post-call tags|post-call"):
                    break
            # click Post-call tags in sidebar
            try:
                if page.get_by_text("Post-call tags", exact=False).count():
                    page.get_by_text("Post-call tags", exact=False).first.click()
                    time.sleep(1.5)
            except Exception:
                pass
        wait_ready(page, r"tag|Tag|Yes|Choice|Score|Add|Post-call", 30)
        tags_ui = has(page, r"Post-call|tag|Yes/No|Choice|Score")
        # try open Add tag / new field type picker
        type_text = type_number = type_date = False
        for sel in ("button:has-text('Add')", "button:has-text('Create')", "button:has-text('New')", "text=Add tag", "text=Add field"):
            try:
                if page.locator(sel).count():
                    page.locator(sel).first.click(timeout=2500)
                    time.sleep(1.2)
                    break
            except Exception:
                pass
        b = body(page)
        type_text = bool(re.search(r"\bText\b", b))
        type_number = bool(re.search(r"\bNumber\b", b))
        type_date = bool(re.search(r"\bDate\b", b))
        # also HTML
        html = page.content()
        if re.search(r'"text"|answerType.*text|type.*Text', html, re.I):
            type_text = type_text or True
        # scan options
        opts = page.evaluate(
            """() => [...document.querySelectorAll('option,[role=option],button,label,div')].map(e=>(e.textContent||'').trim()).filter(t=>/^(Text|Number|Date|Yes\\/No|Choice|Score)$/i.test(t)).filter((v,i,a)=>a.indexOf(v)===i)"""
        )
        OBSERVATIONS.append(f"Post-call tag type options seen: {opts}")
        type_text = type_text or any(re.search(r"^Text$", o, re.I) for o in (opts or []))
        type_number = type_number or any(re.search(r"^Number$", o, re.I) for o in (opts or []))
        type_date = type_date or any(re.search(r"^Date$", o, re.I) for o in (opts or []))
        p_tags = shot(page, "02_post_call_tags")
        if tags_ui and type_text and type_number and type_date:
            add_check(
                "UI-TAG-TYPES",
                "New post-call tag types Text / Number / Date present",
                "PASS",
                f"types text={type_text} number={type_number} date={type_date} opts={opts}",
                p_tags,
                reasons=[f"Post-call tags UI present: {tags_ui}", f"Type picker/options: {opts}", "Text, Number, Date all observed → PASS"],
            )
        elif tags_ui and (type_text or type_number or type_date):
            add_check(
                "UI-TAG-TYPES",
                "New post-call tag types Text / Number / Date present",
                "PARTIAL",
                f"Only some types found text={type_text} number={type_number} date={type_date} opts={opts}",
                p_tags,
                reasons=[f"Partial type coverage: {opts}", "Need all three for full AC"],
            )
        elif tags_ui:
            add_check(
                "UI-TAG-TYPES",
                "New post-call tag types Text / Number / Date present",
                "FAIL",
                f"Post-call tags UI exists but Text/Number/Date not found; opts={opts}",
                p_tags,
                reasons=["Legacy Yes/No/Choice/Score may exist", "New F7 answer types not visible → FAIL"],
            )
        else:
            add_check(
                "UI-TAG-TYPES",
                "New post-call tag types Text / Number / Date present",
                "FAIL",
                "Post-call tags screen not reachable / empty",
                p_tags,
                reasons=["Could not open Post-call tags configuration"],
            )

        # ========== C. Live Test call for session + Tags tab later ==========
        overlay(page, "Start Test call for session + later Tags/history check")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
        started = ensure_call_started(page)
        time.sleep(2)
        sid = capture_sid(page)
        overlay(page, f"Test session {sid or 'n/a'} — short call then hang up path")
        reply = ""
        if started:
            reply = say(page, "Hi, this is a webhook delivery test call. Please confirm you hear me.")
            time.sleep(3)
            sid = capture_sid(page) or sid
        # try end call
        ended = False
        for sel in (
            "button:has-text('End')",
            "button:has-text('Hang up')",
            "button:has-text('End call')",
            "button:has-text('Stop')",
            "[aria-label*='End' i]",
        ):
            try:
                if page.locator(sel).count():
                    page.locator(sel).first.click(timeout=2500)
                    ended = True
                    time.sleep(2)
                    break
            except Exception:
                pass
        p_test = shot(page, "03_test_session")
        add_check(
            "LIVE-SESSION",
            "Test Agent call started (for delivery timing)",
            "PASS" if started and sid else ("PARTIAL" if sid else "FAIL"),
            f"started={started} ended_click={ended} sid={sid} reply_len={len(reply or '')}",
            p_test,
            session_id=sid,
            reasons=[
                f"Access LA Test started={started}",
                f"Session/Call ID: {sid}",
                f"Hang-up control clicked: {ended}",
                "Used for call.ended / call.analyzed timing if webhooks configured",
            ],
        )

        # ========== D. History Tags tab for conversation ==========
        overlay(page, "Open History conversation Tags tab")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/history")
        wait_ready(page, r"conversations?|History|Web call|Search", 45)
        opened = False
        hist_sid = None
        try:
            if page.get_by_text("Web call", exact=False).count():
                page.get_by_text("Web call", exact=False).first.click()
                time.sleep(2.5)
                opened = True
                hist_sid = capture_sid(page) or sid
        except Exception:
            pass
        # click Tags tab
        tags_tab = False
        text_on_tags = False
        for label in ("Tags", "Post-call", "Analysis", "Usage"):
            try:
                if page.get_by_text(label, exact=False).count():
                    page.get_by_text(label, exact=False).first.click()
                    time.sleep(0.8)
                    if label.lower().startswith("tag"):
                        tags_tab = True
            except Exception:
                pass
        b = body(page)
        text_on_tags = bool(re.search(r"Tags|tag value|text field|confidence|analysis", b, re.I))
        p_hist = shot(page, "04_history_tags")
        if opened and tags_tab:
            add_check(
                "TAGS-TAB",
                "Conversation Tags tab visible on History detail",
                "PASS",
                f"opened={opened} tags_tab={tags_tab} hist_sid={hist_sid}",
                p_hist,
                session_id=hist_sid,
                reasons=["History detail opens", "Tags tab present — can verify text/number/date values when tagging runs"],
            )
        elif opened:
            add_check(
                "TAGS-TAB",
                "Conversation Tags tab visible on History detail",
                "PARTIAL",
                f"History opened but Tags tab unclear; hist_sid={hist_sid}",
                p_hist,
                session_id=hist_sid,
                reasons=[f"Body signals: tags-like={text_on_tags}", "Could not confirm dedicated Tags tab"],
            )
        else:
            add_check(
                "TAGS-TAB",
                "Conversation Tags tab visible on History detail",
                "FAIL",
                "Could not open a History conversation",
                p_hist,
                session_id=sid,
            )

        # ========== E. Delivery ACs — depend on Webhooks UI + receiver ==========
        overlay(page, "Delivery / retry / signature AC status")
        # Re-check webhooks page for Resend
        resend_ui = False
        if found_webhooks_page:
            goto(page, f"/organization/{AL_ORG}/webhooks")
            time.sleep(1.5)
            resend_ui = has(page, r"Resend|Retry|Failed|delivery")
            p_del = shot(page, "05_delivery_log")
        else:
            p_del = p_wh

        # call.ended / call.analyzed timing
        if not found_webhooks_page or not webhook_info:
            add_check(
                "AC-ENDED-ANALYZED",
                "call.ended ≤10s and call.analyzed ≤60s to test endpoint",
                "BLOCKED",
                "Blocked: Webhooks UI missing and/or no org webhook configured to our receiver",
                p_del,
                session_id=sid,
                reasons=[
                    "Requires Organization › Webhooks + endpoint we control",
                    f"webhook.site ready: {bool(webhook_info)} url={webhook_info.get('url') if webhook_info else None}",
                    "Did not mutate org webhook config without explicit approval (shared staging)",
                    "Mark BLOCKED per ticket: missing access → don't skip silently",
                ],
            )
            add_check(
                "AC-CALL-FAILED",
                "Never-connected call sends call.failed",
                "BLOCKED",
                "Needs webhook receiver + failed/connect path instrumentation",
                p_del,
                session_id=sid,
                reasons=["No delivery endpoint wired on org", "Phone never-connect path not exercised safely"],
            )
            add_check(
                "AC-RETRY-500",
                "500 retried 5× then failed with Resend button",
                "BLOCKED",
                f"Needs controllable 500 endpoint + delivery log UI; resend_ui_signal={resend_ui}",
                p_del,
                session_id=sid,
                reasons=[
                    "Ticket allows BLOCKED when webhook receiver/access missing",
                    f"Resend/delivery UI signals on page: {resend_ui}",
                ],
            )
            add_check(
                "AC-SIGNATURE",
                "HMAC signature accepts real payload, rejects tampered",
                "BLOCKED",
                "Needs documented signing key + real delivery payload + signature guide link (unfilled in ticket)",
                p_del,
                session_id=sid,
                reasons=[
                    "Jira docs link for signature check is <FILL IN>",
                    "No captured signed payload without webhook delivery",
                ],
            )
        else:
            # If UI exists we still didn't auto-save endpoint on shared org
            add_check(
                "AC-ENDED-ANALYZED",
                "call.ended ≤10s and call.analyzed ≤60s to test endpoint",
                "BLOCKED",
                "Webhooks UI found but endpoint not saved on shared staging org (safety)",
                p_del,
                session_id=sid,
                reasons=["Authorize disposable webhook config on a test org to unblock"],
            )
            add_check(
                "AC-CALL-FAILED",
                "Never-connected call sends call.failed",
                "BLOCKED",
                "Same — needs configured endpoint",
                p_del,
                session_id=sid,
            )
            add_check(
                "AC-RETRY-500",
                "500 retried 5× then failed with Resend button",
                "BLOCKED" if not resend_ui else "PARTIAL",
                f"resend_ui={resend_ui}; full retry not proven without 500 receiver",
                p_del,
                session_id=sid,
            )
            add_check(
                "AC-SIGNATURE",
                "HMAC signature accepts real payload, rejects tampered",
                "BLOCKED",
                "Signing docs link unfilled; no live payload captured",
                p_del,
                session_id=sid,
            )

        # Data fields e2e on Tags + payload
        add_check(
            "AC-TEXT-FIELD",
            "Text field value on Tags tab and in webhook payload",
            "BLOCKED",
            "Needs Text tag configured + analyzed call + payload capture",
            p_hist if p_hist else p_tags,
            session_id=hist_sid or sid,
            reasons=[
                f"Tag types UI status earlier: text={type_text}",
                "Did not mutate shared agent tag schema",
                "Payload half blocked without webhook delivery",
            ],
        )
        add_check(
            "AC-NUMBER-DATE",
            "Number and date fields on Tags tab and in payload",
            "BLOCKED",
            f"Same as text; number={type_number} date={type_date} in UI probe",
            p_tags,
            session_id=hist_sid or sid,
            reasons=["UI presence ≠ end-to-end value in payload", "Blocked pending tag mutate + webhook"],
        )

        # Access checks
        overlay(page, "Access: Org Admin view only in this account")
        p_access = shot(page, "06_access_org_admin")
        add_check(
            "ACCESS-MEMBER",
            "Member role restrictions for webhooks",
            "BLOCKED",
            "Only Org Admin account available in this run — Member account not provided",
            p_access,
            session_id=sid,
            reasons=["Ticket: fill Member account — not provided", "Mark BLOCKED"],
        )
        add_check(
            "ACCESS-2ND-ORG",
            "Second-org isolation for webhooks",
            "BLOCKED",
            "Second-org account not provided in ticket fill-ins",
            p_access,
            session_id=sid,
            reasons=["Need second org credentials to prove isolation"],
        )

        # Export conversation (orientation — serializer shared with webhook)
        overlay(page, "Export conversation control (payload serializer orientation)")
        if hist_sid or opened:
            goto(page, page.url if "/history/" in page.url else f"/organization/{AL_ORG}/agent/{AL_AGENT}/history")
            time.sleep(1)
            if "/history/" not in page.url:
                try:
                    page.get_by_text("Web call", exact=False).first.click()
                    time.sleep(2)
                except Exception:
                    pass
        export_btn = has(page, r"Export conversation|Export")
        p_exp = shot(page, "07_export_conversation")
        add_check(
            "EXPORT-ORIENT",
            "Export conversation present (webhook payload serializer orientation)",
            "PASS" if export_btn else "PARTIAL",
            f"export_control={export_btn}",
            p_exp,
            session_id=hist_sid or sid,
            reasons=["Ticket: webhook payload uses same serializer as export", f"Export control found: {export_btn}"],
        )

        # Console errors light check
        overlay(page, "Done — saving video")
        time.sleep(4)
        try:
            v = page.video.path() if page.video else None
        except Exception:
            v = None
        ctx.close()
        browser.close()

    videos = sorted(VID.glob("*.webm"), key=lambda x: x.stat().st_mtime, reverse=True)
    if videos:
        final = VID / f"GIFIC223_F7_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.webm"
        videos[0].replace(final)
        OBSERVATIONS.append(f"Video: {final}")

    # Poll webhook.site just in case something arrived
    if webhook_info:
        reqs = fetch_webhook_requests(webhook_info["uuid"])
        OBSERVATIONS.append(f"webhook.site requests seen (unconfigured org): {len(reqs)}")

    write_report(webhook_info)
    print(json.dumps({r["key"]: r["status"] for r in CHECKS}, indent=2))


if __name__ == "__main__":
    main()
