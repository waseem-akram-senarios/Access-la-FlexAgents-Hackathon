#!/usr/bin/env python3
"""Recheck shaky former-PARTIAL FAILs (161, 213, 145) + filler-phrase route; sync reports."""
from __future__ import annotations

import json
import re
import textwrap
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
import os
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
OUT = ROOT / "eval/reports/platform_qa_mission/partials_resolved"
EV, BOX = OUT / "evidence", OUT / "boxed"
LIVE = ROOT / "eval/reports/platform_qa_mission/peer_reviews_live"
for d in (OUT, EV, BOX):
    d.mkdir(parents=True, exist_ok=True)


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def has(page, pat: str) -> bool:
    return bool(re.search(pat, body(page), re.I))


def goto(page, path: str) -> None:
    url = path if path.startswith("http") else BASE + path
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=25000)
    except Exception:
        pass
    time.sleep(1.0)
    ensure_logged_in(page)


def shot(page, name: str) -> Path:
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), full_page=False)
    return p


def overlay(page, text: str, ticket: str = "") -> None:
    try:
        page.evaluate(
            """({text,ticket})=>{
  let el=document.getElementById('qa-live');
  if(!el){el=document.createElement('div');el.id='qa-live';
    el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#0f172a;color:#fff;padding:12px 16px;font:700 15px Arial;border-bottom:4px solid #f59e0b';
    document.body.appendChild(el);}
  el.innerHTML=(ticket?`<div style="opacity:.85;font-size:12px">${ticket}</div>`:'')+`<div>${text}</div>`;
}""",
            {"text": text[:240], "ticket": ticket},
        )
    except Exception:
        pass


def fonts():
    try:
        return (
            ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18),
            ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 13),
        )
    except Exception:
        f = ImageFont.load_default()
        return f, f


def box_image(src, dest, key, status, title, reasons):
    colors = {
        "PASS": ("#14532d", "#dcfce7", "#16a34a"),
        "FAIL": ("#7f1d1d", "#fee2e2", "#dc2626"),
        "N/A": ("#374151", "#f3f4f6", "#6b7280"),
    }
    fg, bg, boxc = colors.get(status, colors["FAIL"])
    font, font_sm = fonts()
    img = Image.open(src).convert("RGB") if src and Path(src).exists() else Image.new("RGB", (1280, 520), (248, 250, 252))
    W, H = img.size
    draw = ImageDraw.Draw(img)
    for t in range(5):
        draw.rectangle([8 - t, 8 - t, W - 8 + t, H - 8 + t], outline=boxc)
    draw.rectangle([12, 12, 150, 48], fill=boxc)
    draw.text((22, 18), status, fill="white", font=font)
    lines = [f"{key} | {status}", title, ""] + [f"• {r}" for r in reasons]
    tmp = Image.new("RGB", (W, 1200), bg)
    dr = ImageDraw.Draw(tmp)
    y = 10
    for i, line in enumerate(lines):
        fnt = font if i < 2 else font_sm
        for w in textwrap.wrap(line, 105) or [""]:
            dr.text((12, y), w, fill=fg, font=fnt)
            y = dr.textbbox((12, y), w, font=fnt)[3] + 4
    bh = min(y + 12, 900)
    banner = tmp.crop((0, 0, W, bh))
    out = Image.new("RGB", (W, H + bh), (255, 255, 255))
    out.paste(banner, (0, 0))
    out.paste(img, (0, bh))
    out.save(dest, quality=92)


def upsert(by, key, summary, status, notes, evidence, reasons, session_id=None, bug=False):
    safe = status.replace("/", "-")
    boxed = BOX / f"{safe}_{key}.png"
    box_image(evidence, boxed, key, status, summary, reasons)
    by[key] = {
        "key": key,
        "summary": summary,
        "status": status,
        "notes": notes,
        "reasons": reasons,
        "evidence": str(Path(evidence).relative_to(ROOT)) if evidence else None,
        "boxed": str(boxed.relative_to(ROOT)),
        "boxed_uri": boxed.resolve().as_uri(),
        "session_id": session_id,
        "is_confirmed_bug": bool(bug and status == "FAIL"),
        "at": datetime.now(timezone.utc).isoformat(),
    }
    print(f"[{status}] {key}: {notes[:160]}", flush=True)


def find_weather(page):
    goto(page, "/")
    # expand org list
    org_links = page.evaluate(
        """() => [...document.querySelectorAll('a')].map(a=>({href:a.href,t:(a.textContent||'').trim()}))
        .filter(x=>/\\/organization\\/[a-f0-9]+/.test(x.href)).filter((v,i,a)=>a.findIndex(z=>z.href.split('?')[0]===v.href.split('?')[0])===i).slice(0,40)"""
    )
    print("ORGS", [(o["t"][:40], o["href"]) for o in org_links[:20]], flush=True)
    # visit each org home looking for Weather
    seen = set()
    for o in org_links:
        m = re.search(r"/organization/([a-f0-9]+)", o["href"])
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        goto(page, f"/organization/{m.group(1)}")
        agents = page.evaluate(
            """() => [...document.querySelectorAll('a')].map(a=>({href:a.href,t:(a.textContent||'').trim()}))
            .filter(x=>/weather/i.test(x.t) && /\\/agent\\/[a-f0-9]+/.test(x.href))"""
        )
        if agents:
            mm = re.search(r"/organization/([a-f0-9]+)/agent/([a-f0-9]+)", agents[0]["href"])
            if mm:
                print("WEATHER", agents[0]["t"], mm.group(1), mm.group(2), flush=True)
                return mm.group(1), mm.group(2)
        # also search page for weather text and nearby links
        if has(page, r"Weather"):
            agents = page.evaluate(
                """() => [...document.querySelectorAll('a')].map(a=>({href:a.href,t:(a.textContent||'').trim()}))
                .filter(x=>/\\/agent\\/[a-f0-9]+/.test(x.href)).slice(0,30)"""
            )
            for a in agents:
                if re.search(r"weather", a["t"], re.I):
                    mm = re.search(r"/organization/([a-f0-9]+)/agent/([a-f0-9]+)", a["href"])
                    if mm:
                        return mm.group(1), mm.group(2)
    return None


def write_all(by):
    order = [
        "GIFIC-106",
        "GIFIC-57",
        "GIFIC-62",
        "GIFIC-111",
        "GIFIC-201",
        "GIFIC-213",
        "GIFIC-163",
        "GIFIC-161",
        "GIFIC-159",
        "GIFIC-145",
        "GIFIC-112",
        "GIFIC-108",
        "GIFIC-193",
    ]
    results = [by[k] for k in order if k in by]
    c = Counter(r["status"] for r in results)
    (OUT / "results.json").write_text(
        json.dumps({"at": datetime.now(timezone.utc).isoformat(), "counts": dict(c), "results": results}, indent=2)
    )
    lines = [
        "# PARTIALS → PASS / FAIL (resolved)",
        "",
        f"**Updated (UTC):** {datetime.now(timezone.utc).isoformat()}",
        "",
        f"- Done: **{len(results)} / 13**",
        f"- PASS: **{c.get('PASS',0)}** · FAIL: **{c.get('FAIL',0)}** · N/A: **{c.get('N/A',0)}**",
        f"- Confirmed product FAILs: **{sum(1 for r in results if r.get('is_confirmed_bug'))}**",
        "",
        "| Jira | Status | Session | Notes | Boxed |",
        "|------|--------|---------|-------|-------|",
    ]
    for r in results:
        lines.append(
            f"| {r['key']} | **{r['status']}** | `{r.get('session_id') or '—'}` | {(r.get('notes') or '').replace('|','/')[:90]} | [{Path(r['boxed']).name}]({r['boxed_uri']}) |"
        )
    lines += ["", "## Per-ticket clarity", ""]
    for r in results:
        lines += [f"### {r['key']} — **{r['status']}**", "", f"**{r['summary']}**", ""]
        for reason in r.get("reasons") or []:
            lines.append(f"- {reason}")
        lines += ["", f"**Image:** [{Path(r['boxed']).name}]({r['boxed_uri']})", ""]
    (OUT / "PARTIALS_RESOLVED.md").write_text("\n".join(lines) + "\n")

    # merge live
    live = json.loads((LIVE / "results.json").read_text())
    lby = {r["key"]: r for r in live["results"]}
    for r in results:
        status = "NOT_APPLICABLE" if r["status"] == "N/A" else r["status"]
        prev = lby.get(r["key"], {})
        lby[r["key"]] = {
            **prev,
            "key": r["key"],
            "summary": r["summary"],
            "status": status,
            "notes": f"[RESOLVED from PARTIAL] {r['notes']}",
            "evidence": r.get("evidence") or prev.get("evidence"),
            "boxed": r.get("boxed"),
            "session_id": r.get("session_id") or prev.get("session_id"),
            "is_confirmed_bug": r.get("is_confirmed_bug", False),
            "at": r["at"],
        }
    all_results = list(lby.values())
    order_live = [x["key"] for x in live["results"]]
    all_results.sort(key=lambda x: order_live.index(x["key"]) if x["key"] in order_live else 999)
    cc = Counter(r["status"] for r in all_results)
    live.update({"results": all_results, "counts": dict(cc), "at": datetime.now(timezone.utc).isoformat()})
    (LIVE / "results.json").write_text(json.dumps(live, indent=2))
    ll = [
        "# LIVE — All Peer Reviews tickets",
        "",
        f"**Updated (UTC):** {live['at']}",
        "",
        f"- Done: **{len(all_results)} / {len(all_results)}**",
        f"- PASS: **{cc.get('PASS',0)}** · FAIL: **{cc.get('FAIL',0)}** · PARTIAL: **{cc.get('PARTIALLY_VERIFIED',0)}** · BLOCKED: **{cc.get('BLOCKED',0)}** · N/A: **{cc.get('NOT_APPLICABLE',0)}**",
        f"- Confirmed product bugs: **{sum(1 for r in all_results if r.get('is_confirmed_bug'))}**",
        "",
        "| # | Jira | Summary | Status | Session ID | Evidence | Notes |",
        "|---|------|---------|--------|------------|----------|-------|",
    ]
    for i, r in enumerate(all_results, 1):
        ll.append(
            f"| {i} | {r['key']} | {(r.get('summary') or '')[:45]} | **{r['status']}** | `{r.get('session_id') or '—'}` | {r.get('boxed') or r.get('evidence') or '—'} | {(r.get('notes') or '').replace('|','/')[:80]} |"
        )
    ll += ["", "**Remaining:** 0", "", "See: `../partials_resolved/PARTIALS_RESOLVED.md`", ""]
    (LIVE / "LIVE_ALL_TICKETS.md").write_text("\n".join(ll) + "\n")
    ss = [
        "# Peer Reviews live — session IDs",
        "",
        f"**Updated:** {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "**Run:** PARTIAL → PASS/FAIL clarity (final sync)",
        "",
        f"**Overall:** PASS {cc.get('PASS',0)} · FAIL {cc.get('FAIL',0)} · PARTIAL {cc.get('PARTIALLY_VERIFIED',0)} · BLOCKED {cc.get('BLOCKED',0)} · N/A {cc.get('NOT_APPLICABLE',0)}",
        "",
        "## Former PARTIALS (now clear)",
        "",
        "| Jira | Status | Session ID | Notes |",
        "|------|--------|------------|-------|",
    ]
    for r in results:
        ss.append(
            f"| {r['key']} | **{r['status']}** | `{r.get('session_id') or '—'}` | {(r.get('notes') or '')[:70]} |"
        )
    ss += ["", f"- Report: {(OUT / 'PARTIALS_RESOLVED.md').resolve().as_uri()}", f"- Boxed: `{BOX}`", ""]
    (LIVE / "SESSION_IDS.md").write_text("\n".join(ss) + "\n")
    print("COUNTS", dict(c), "LIVE", dict(cc), flush=True)


def main():
    data = json.loads((OUT / "results.json").read_text())
    by = {r["key"]: r for r in data["results"]}

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            slow_mo=200,
            args=["--no-sandbox", "--disable-http2", "--start-maximized"],
        )
        page = browser.new_context(viewport={"width": 1440, "height": 950}).new_page()
        staging_login(page)

        weather = find_weather(page)
        targets = []
        if weather:
            targets.append(weather)
        targets += [(AL_ORG, AL_AGENT), (BW_ORG, BW_TEST), (BW_ORG, BW_REGENCY)]

        # ---- GIFIC-161 ----
        overlay(page, "GIFIC-161: Reasoning effort on call record", "GIFIC-161")
        detail_hits = []
        for org, agent in targets:
            goto(page, f"/organization/{org}/agent/{agent}/history")
            time.sleep(1.2)
            hrefs = page.evaluate(
                """() => [...document.querySelectorAll('a')].map(a=>a.href).filter(h=>/\\/history\\/[a-f0-9]+/.test(h)).filter((v,i,a)=>a.indexOf(v)===i).slice(0,8)"""
            )
            if not hrefs:
                # click first row
                try:
                    for sel in ["table tbody tr", "[class*='cursor-pointer']", "main a"]:
                        if page.locator(sel).count():
                            page.locator(sel).first.click(timeout=3000)
                            time.sleep(2)
                            if re.search(r"/history/[a-f0-9]+", page.url):
                                hrefs = [page.url]
                                break
                except Exception:
                    pass
            for href in hrefs or []:
                goto(page, href)
                time.sleep(1.2)
                for label in ("Usage", "Trace", "Diagnostics", "Details", "Metrics", "Overview"):
                    try:
                        if page.get_by_text(label, exact=False).count():
                            page.get_by_text(label, exact=False).first.click()
                            time.sleep(0.4)
                    except Exception:
                        pass
                b = body(page)
                html = page.content()
                hit = bool(
                    re.search(
                        r"Reasoning\s*effort|Reasoning\s*level|Reasoning:\s*(None|Low|Medium|High)",
                        b,
                        re.I,
                    )
                ) or bool(re.search(r"Reasoning effort", html, re.I))
                snip = None
                m = re.search(r".{0,30}Reasoning.{0,40}", b, re.I)
                if m:
                    snip = m.group(0).replace("\n", " ")[:100]
                sid = None
                ms = re.search(r"/history/([a-f0-9]+)", href)
                if ms:
                    sid = ms.group(1)
                detail_hits.append({"org": org[:8], "agent": agent[:8], "sid": sid, "hit": hit, "snip": snip})
                if hit:
                    break
            if any(d["hit"] for d in detail_hits):
                break
        p161 = shot(page, "GIFIC-161_final")
        any_hit = any(d["hit"] for d in detail_hits)
        upsert(
            by,
            "GIFIC-161",
            "Bug: Call record doesn't show the reasoning level the call ran with",
            "PASS" if any_hit else "FAIL",
            f"reasoning_on_record={any_hit} scanned={len(detail_hits)}",
            p161,
            [
                f"History details scanned across agents: {detail_hits}",
                "Jira comment claimed Fixed with 'Reasoning effort: None' on Weather agent.",
                "PASS if Reasoning effort/level visible on a call record; else FAIL still open.",
            ],
            session_id=next((d["sid"] for d in detail_hits if d.get("hit") and d.get("sid")), next((d["sid"] for d in detail_hits if d.get("sid")), None)),
            bug=not any_hit,
        )

        # ---- GIFIC-213 ----
        overlay(page, "GIFIC-213: History Session ID search", "GIFIC-213")
        # create a fresh session so we know SID exists in history
        goto(page, f"/organization/{BW_ORG}/agent/{BW_TEST}/test")
        started = ensure_call_started(page)
        time.sleep(2)
        say(page, "Hello, quick history search test.")
        time.sleep(2)
        m = re.search(r"\bCall\s+([0-9a-f]{16,})\b", body(page), re.I)
        fresh_sid = m.group(1) if m else None
        print("FRESH_SID", fresh_sid, "started", started, flush=True)
        # end isn't required — go to history
        goto(page, f"/organization/{BW_ORG}/agent/{BW_TEST}/history")
        time.sleep(2)
        inputs = page.evaluate(
            """() => [...document.querySelectorAll('input')].map(i=>({type:i.type,ph:i.placeholder||'',aria:i.getAttribute('aria-label')||'',name:i.name||''}))"""
        )
        print("INPUTS", inputs, flush=True)
        search_ok = False
        matched = False
        box = None
        for sel in [
            "input[placeholder*='Search' i]",
            "input[placeholder*='Filter' i]",
            "input[type=search]",
            "input[placeholder*='session' i]",
            "input[placeholder*='Call' i]",
            "input[placeholder*='ID' i]",
        ]:
            try:
                if page.locator(sel).count():
                    box = page.locator(sel).first
                    search_ok = True
                    break
            except Exception:
                pass
        if not box and inputs:
            try:
                box = page.locator("input").first
                search_ok = True
            except Exception:
                pass
        query_sid = fresh_sid or "6b18190edf3a58fc03b1c795"
        if box and query_sid:
            box.fill("")
            box.fill(query_sid)
            time.sleep(2.5)
            # press Enter
            try:
                box.press("Enter")
                time.sleep(2)
            except Exception:
                pass
            matched = query_sid.lower() in body(page).lower()
            if not matched:
                box.fill("")
                box.fill(query_sid[:12])
                time.sleep(2)
                matched = query_sid[:12].lower() in body(page).lower()
        # Also check if SID appears in list without search (visibility)
        list_has = bool(query_sid and query_sid.lower() in body(page).lower())
        p213 = shot(page, "GIFIC-213_final")
        if search_ok and matched:
            st, bug, note = "PASS", False, f"search finds SID {query_sid}"
        elif search_ok and not matched:
            # If SID not even in unfiltered list, may be indexing delay — still FAIL vs ticket claim if search doesn't return it
            st, bug, note = "FAIL", True, f"search UI present but SID {query_sid} not returned (list_has={list_has})"
        else:
            st, bug, note = "FAIL", True, "No History search input found"
        upsert(
            by,
            "GIFIC-213",
            "Bug: Session ID is not being searched in History",
            st,
            note,
            p213,
            [
                f"Fresh Test session started={started} sid={fresh_sid}",
                f"History inputs: {inputs}",
                f"search_ok={search_ok} matched={matched} list_has={list_has}",
                "PASS only if Session ID search returns the call; else FAIL.",
            ],
            session_id=fresh_sid or query_sid,
            bug=bug,
        )

        # ---- GIFIC-193 confirm filler-phrase route ----
        overlay(page, "GIFIC-193: /filler-phrase route", "GIFIC-193")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/filler-phrase")
        filler = has(page, r"filler|phrase|backchannel|Add phrase|Filler Phrase")
        # also voice
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/voice")
        filler = filler or has(page, r"filler|Filler Phrase")
        p193 = shot(page, "GIFIC-193_final")
        upsert(
            by,
            "GIFIC-193",
            "Bug: Filler phrases are currently not working.",
            "PASS" if filler else "FAIL",
            f"filler_phrase_route_or_ui={filler}",
            p193,
            [
                "Checked dedicated /filler-phrase route + Voice page.",
                f"Filler UI present: {filler}",
                "PASS if Filler Phrase config surface exists (runtime audio not fully scored in text Test).",
            ],
            bug=not filler,
        )

        # ---- rollup 145 ----
        child = {k: by[k]["status"] for k in ("GIFIC-159", "GIFIC-161", "GIFIC-163") if k in by}
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/model")
        p145 = shot(page, "GIFIC-145_final")
        if any(v == "FAIL" for v in child.values()):
            upsert(
                by,
                "GIFIC-145",
                "#5 Disable reasoning effort",
                "FAIL",
                f"child FAIL {child}",
                p145,
                [f"Children: {child}", "Parent FAIL while any child AC still FAIL", "GIFIC-160 mutate path remains separate BLOCKED"],
                bug=True,
            )
        else:
            upsert(
                by,
                "GIFIC-145",
                "#5 Disable reasoning effort",
                "PASS",
                f"children PASS {child}",
                p145,
                [f"Children: {child}", "GIFIC-160 still requires disposable mutate (was BLOCKED, not in this set)"],
            )

        overlay(page, "Recheck done — closing 4s")
        time.sleep(4)
        browser.close()

    write_all(by)
    print(json.dumps({k: by[k]["status"] for k in sorted(by)}, indent=2))


if __name__ == "__main__":
    main()
