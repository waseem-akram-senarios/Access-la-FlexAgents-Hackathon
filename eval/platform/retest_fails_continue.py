#!/usr/bin/env python3
"""Continue testing: retest confirmed FAILs + note BLOCKED. Headed, with boxed images."""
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

OUT = ROOT / "eval/reports/platform_qa_mission/fails_retest"
EV, BOX, VID = OUT / "evidence", OUT / "boxed", OUT / "videos"
LIVE = ROOT / "eval/reports/platform_qa_mission/peer_reviews_live"
for d in (OUT, EV, BOX, VID):
    d.mkdir(parents=True, exist_ok=True)

RESULTS: list[dict] = []


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def has(page, pat: str) -> bool:
    return bool(re.search(pat, body(page), re.I))


def overlay(page, text: str, ticket: str = "") -> None:
    try:
        page.evaluate(
            """({text,ticket})=>{
  let el=document.getElementById('qa-live');
  if(!el){el=document.createElement('div');el.id='qa-live';
    el.style.cssText='position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#7f1d1d;color:#fff;padding:12px 16px;font:700 15px Arial;border-bottom:4px solid #fbbf24';
    document.body.appendChild(el);}
  el.innerHTML=(ticket?`<div style="opacity:.9;font-size:12px">${ticket}</div>`:'')+`<div>${text}</div>`;
}""",
            {"text": text[:240], "ticket": ticket},
        )
    except Exception:
        pass


def goto(page, path: str) -> None:
    url = path if path.startswith("http") else BASE + path
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=30000)
    except Exception:
        pass
    time.sleep(1.2)
    ensure_logged_in(page)


def shot(page, name: str) -> Path:
    p = EV / f"{name}.png"
    page.screenshot(path=str(p), full_page=False)
    return p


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
        "BLOCKED": ("#1e3a5f", "#dbeafe", "#2563eb"),
    }
    fg, bg, boxc = colors.get(status, colors["FAIL"])
    font, font_sm = fonts()
    img = Image.open(src).convert("RGB") if src and Path(src).exists() else Image.new("RGB", (1280, 520), (248, 250, 252))
    W, H = img.size
    draw = ImageDraw.Draw(img)
    for t in range(5):
        draw.rectangle([8 - t, 8 - t, W - 8 + t, H - 8 + t], outline=boxc)
    draw.rectangle([12, 12, 160, 48], fill=boxc)
    draw.text((22, 18), status, fill="white", font=font)
    lines = [f"{key} | {status}", title, ""] + [f"• {r}" for r in reasons]
    tmp = Image.new("RGB", (W, 1100), bg)
    dr = ImageDraw.Draw(tmp)
    y = 10
    for i, line in enumerate(lines):
        fnt = font if i < 2 else font_sm
        for w in textwrap.wrap(line, 105) or [""]:
            dr.text((12, y), w, fill=fg, font=fnt)
            y = dr.textbbox((12, y), w, font=fnt)[3] + 4
    bh = min(y + 12, 880)
    banner = tmp.crop((0, 0, W, bh))
    out = Image.new("RGB", (W, H + bh), (255, 255, 255))
    out.paste(banner, (0, 0))
    out.paste(img, (0, bh))
    out.save(dest, quality=92)


def record(key, summary, status, notes, evidence, reasons, session_id=None, bug=False):
    boxed = BOX / f"{status}_{key}.png"
    box_image(evidence, boxed, key, status, summary, reasons)
    row = {
        "key": key,
        "summary": summary,
        "status": status,
        "notes": notes,
        "reasons": reasons,
        "evidence": str(Path(evidence).relative_to(ROOT)),
        "boxed": str(boxed.relative_to(ROOT)),
        "boxed_uri": boxed.resolve().as_uri(),
        "session_id": session_id,
        "is_confirmed_bug": bool(bug and status == "FAIL"),
        "at": datetime.now(timezone.utc).isoformat(),
    }
    RESULTS.append(row)
    print(f"[{status}] {key}: {notes[:160]}", flush=True)
    write_md()


def write_md():
    c = Counter(r["status"] for r in RESULTS)
    lines = [
        "# FAIL / BLOCKED continue retest",
        "",
        f"**Updated (UTC):** {datetime.now(timezone.utc).isoformat()}",
        "",
        f"- Done: **{len(RESULTS)}**",
        f"- PASS: **{c.get('PASS',0)}** · FAIL: **{c.get('FAIL',0)}** · BLOCKED: **{c.get('BLOCKED',0)}**",
        f"- Confirmed bugs: **{sum(1 for r in RESULTS if r.get('is_confirmed_bug'))}**",
        "",
        "| Jira | Status | Session | Notes | Boxed |",
        "|------|--------|---------|-------|-------|",
    ]
    for r in RESULTS:
        lines.append(
            f"| {r['key']} | **{r['status']}** | `{r.get('session_id') or '—'}` | {(r.get('notes') or '').replace('|','/')[:90]} | [{Path(r['boxed']).name}]({r['boxed_uri']}) |"
        )
    lines += ["", "## Details", ""]
    for r in RESULTS:
        lines += [f"### {r['key']} — **{r['status']}**", "", f"**{r['summary']}**", ""]
        for reason in r.get("reasons") or []:
            lines.append(f"- {reason}")
        lines += ["", f"**Image:** [{Path(r['boxed']).name}]({r['boxed_uri']})", ""]
    (OUT / "FAILS_RETEST.md").write_text("\n".join(lines) + "\n")
    (OUT / "results.json").write_text(
        json.dumps({"at": datetime.now(timezone.utc).isoformat(), "counts": dict(c), "results": RESULTS}, indent=2)
    )


def wait_not_loading(page, timeout=45):
    for _ in range(timeout):
        b = body(page).lower()
        if "loading organizations" in b or b.strip().endswith("loading…") or "loading..." == b[-12:]:
            time.sleep(1)
            continue
        if "loading" in b and page.locator("text=Loading organizations").count():
            time.sleep(1)
            continue
        break


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            slow_mo=200,
            args=["--no-sandbox", "--disable-http2", "--start-maximized"],
        )
        ctx = browser.new_context(
            viewport={"width": 1440, "height": 950},
            record_video_dir=str(VID),
            record_video_size={"width": 1440, "height": 950},
        )
        page = ctx.new_page()
        staging_login(page)

        # ========== GIFIC-57 / 62 CSV ==========
        overlay(page, "Retest GIFIC-57/62: Knowledge QnAs CSV import", "GIFIC-57")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/knowledge-base")
        wait_not_loading(page, 50)
        # wait for KB cards
        for _ in range(30):
            if has(page, r"QnAs|Documents|Websites"):
                break
            time.sleep(1)
        # click QnAs
        for tab in ("QnAs", "Q&A", "QA"):
            try:
                if page.get_by_text(tab, exact=False).count():
                    page.get_by_text(tab, exact=False).first.click()
                    time.sleep(1.5)
                    break
            except Exception:
                pass
        wait_not_loading(page, 20)
        # open Add / Import menus
        csv_found = has(page, r"import\s*(qna|q&a|qa)?\s*(via\s*)?csv|csv\s*import|Upload CSV|Bulk import|Import QnA|Import Q&A")
        actions = page.evaluate(
            """() => [...document.querySelectorAll('button,a,[role=menuitem]')].map(e=>(e.textContent||'').trim()).filter(Boolean).slice(0,80)"""
        )
        for txt in ("Import", "Add", "Upload", "More", "⋯"):
            try:
                loc = page.get_by_text(txt, exact=False)
                if loc.count():
                    loc.first.click(timeout=2000)
                    time.sleep(0.8)
                    if has(page, r"csv|CSV"):
                        csv_found = True
            except Exception:
                pass
        # Documents tab too
        try:
            if page.get_by_text("Documents", exact=False).count():
                page.get_by_text("Documents", exact=False).first.click()
                time.sleep(1.2)
                if has(page, r"import.*csv|csv.*import|Upload CSV"):
                    csv_found = True
        except Exception:
            pass
        p57 = shot(page, "GIFIC-57_62")
        st = "PASS" if csv_found else "FAIL"
        reasons = [
            f"CSV/Import QnA control found: {csv_found}",
            f"Visible actions sample: {actions[:25]}",
            "Checked Knowledge base QnAs + Documents on Access LA after full load.",
            "PASS if Import CSV exists; else FAIL (feature missing on staging).",
        ]
        record("GIFIC-57", "Add bulk Q&A import via CSV", st, f"csv_found={csv_found}", p57, reasons, bug=not csv_found)
        record("GIFIC-62", "Import QnA via csv CSV", st, f"csv_found={csv_found}", p57, reasons, bug=not csv_found)

        # ========== GIFIC-111 Turn detector ==========
        overlay(page, "Retest GIFIC-111: Turn detector on Voice", "GIFIC-111")
        hits = {}
        for org, agent, tag in [
            (AL_ORG, AL_AGENT, "al"),
            (BW_ORG, BW_REGENCY, "bw"),
        ]:
            for route in ("voice", "behavior", "filler-phrase"):
                goto(page, f"/organization/{org}/agent/{agent}/{route}")
                wait_not_loading(page, 20)
                key = f"{tag}/{route}"
                hits[key] = has(
                    page,
                    r"turn\s*detector|turn-detector|endpointing|end[\s-]?of[\s-]?turn|turn detection|smart turn|\bVAD\b|silence detection",
                )
                hits[key + "_html"] = bool(
                    page.evaluate(
                        """() => /turn.?detector|endpointing|endOfTurn|turn_detection|TurnDetector/i.test(document.body.innerHTML)"""
                    )
                )
        # scroll voice page for hidden sections
        goto(page, f"/organization/{BW_ORG}/agent/{BW_REGENCY}/voice")
        page.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(0.8)
        hits["bw/voice_scrolled"] = has(
            page, r"turn\s*detector|endpointing|end of turn|turn detection|\bVAD\b"
        )
        p111 = shot(page, "GIFIC-111")
        found = any(v for v in hits.values() if v)
        record(
            "GIFIC-111",
            "Turn detector for Agents on Voice dashboard",
            "PASS" if found else "FAIL",
            f"turn_detector_found={found} hits={hits}",
            p111,
            [
                f"Deep scan Access LA + Barwood Regency: {hits}",
                "Expected: Turn detector control on Voice dashboard.",
                "Absent after multi-route + HTML scan → FAIL.",
            ],
            bug=not found,
        )

        # ========== GIFIC-201 MCP ==========
        overlay(page, "Retest GIFIC-201: MCP UI", "GIFIC-201")
        mcp = {}
        for route in ("tools", "sub-agents", "basic-info", "prompt", "webhooks"):
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/{route}")
            wait_not_loading(page, 15)
            mcp[route] = has(page, r"\bMCP\b|Model Context Protocol|mcp server|MCP Server")
            mcp[route + "_html"] = bool(
                page.evaluate("""() => /\\bMCP\\b|Model Context Protocol|mcpServers?/i.test(document.body.innerHTML)""")
            )
        goto(page, f"/organization/{AL_ORG}")
        wait_not_loading(page, 20)
        mcp["org"] = has(page, r"\bMCP\b|Model Context Protocol")
        for label in ("Integrations", "Developers", "Settings", "API", "Connections"):
            try:
                if page.get_by_text(label, exact=False).count():
                    page.get_by_text(label, exact=False).first.click()
                    time.sleep(1.2)
                    mcp[label] = has(page, r"\bMCP\b|Model Context Protocol")
            except Exception:
                pass
        p201 = shot(page, "GIFIC-201")
        found201 = any(mcp.values())
        record(
            "GIFIC-201",
            "MCP",
            "PASS" if found201 else "FAIL",
            f"mcp_ui={found201} hits={mcp}",
            p201,
            [
                f"MCP probe: {mcp}",
                "Ticket expects MCP delivery on platform.",
                "No MCP UI on staging → FAIL.",
            ],
            bug=not found201,
        )

        # ========== GIFIC-213 Session ID search ==========
        overlay(page, "Retest GIFIC-213: History Call ID search", "GIFIC-213")
        goto(page, f"/organization/{BW_ORG}/agent/{BW_REGENCY}/history")
        for _ in range(40):
            if re.search(r"\d+\s+conversations?", body(page), re.I) and page.get_by_text("Web call", exact=False).count():
                break
            time.sleep(1)
        # open a call to get SID
        try:
            page.get_by_text("Web call", exact=False).first.click()
            time.sleep(2.5)
        except Exception:
            pass
        sid = None
        m = re.search(r"/history/([a-f0-9]+)", page.url)
        if m:
            sid = m.group(1)
        if not sid:
            m = re.search(r"\b([0-9a-f]{24})\b", body(page))
            if m:
                sid = m.group(1)
        print("OPENED_SID", sid, page.url, flush=True)
        # back to list + search
        goto(page, f"/organization/{BW_ORG}/agent/{BW_REGENCY}/history")
        for _ in range(40):
            if page.locator('input[aria-label*="Search" i], input[placeholder*="Search" i]').count():
                break
            time.sleep(1)
        box = page.locator(
            'input[aria-label*="Search" i], input[placeholder*="Search" i], input[placeholder*="call id" i], input[placeholder*="transcript" i]'
        )
        search_ok = box.count() > 0
        matched = False
        empty = False
        if search_ok and sid:
            box.first.fill("")
            box.first.fill(sid)
            time.sleep(1)
            box.first.press("Enter")
            time.sleep(3)
            b = body(page)
            empty = bool(re.search(r"No conversations match", b, re.I))
            web = page.get_by_text("Web call", exact=False).count()
            matched = (not empty) and web > 0
            print("213 search empty", empty, "web", web, "matched", matched, flush=True)
        p213 = shot(page, "GIFIC-213")
        if search_ok and matched:
            st213, bug213 = "PASS", False
            note213 = f"search finds SID {sid}"
        elif search_ok and sid and not matched:
            st213, bug213 = "FAIL", True
            note213 = f"search UI present but SID {sid} returns no conversations (empty={empty})"
        else:
            st213, bug213 = "FAIL", True
            note213 = f"search_ok={search_ok} sid={sid}"
        record(
            "GIFIC-213",
            "Bug: Session ID is not being searched in History",
            st213,
            note213,
            p213,
            [
                f"Opened real History call then searched its SID: {sid}",
                f"Search box present: {search_ok}; empty state: {empty}; matched: {matched}",
                "PASS only if Call ID search returns that conversation; else FAIL.",
            ],
            session_id=sid,
            bug=bug213,
        )

        # ========== BLOCKED 64 / 120 / 160 (read-only confirm still blocked) ==========
        overlay(page, "Confirm BLOCKED: delete cleanup + reasoning mutate", "GIFIC-64")
        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}")
        wait_not_loading(page, 20)
        delete_visible = has(page, r"Delete Agent|Danger Zone")
        p64 = shot(page, "GIFIC-64_120")
        record(
            "GIFIC-64",
            "Agent Delete CleanUp",
            "BLOCKED",
            f"Delete UI visible={delete_visible}; destructive delete not executed",
            p64,
            [
                f"Danger Zone / Delete Agent visible: {delete_visible}",
                "Proving cleanup requires deleting an agent — forbidden on customer staging agents.",
                "Still BLOCKED until disposable agent authorized.",
            ],
        )
        record(
            "GIFIC-120",
            "Agent deletion cleanup for the new base and u",
            "BLOCKED",
            "Same destructive dependency as GIFIC-64",
            p64,
            [
                "Same as GIFIC-64 — needs authorized disposable agent delete.",
                "UI presence ≠ cleanup verified.",
            ],
        )

        goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/model")
        wait_not_loading(page, 20)
        reasoning = has(page, r"Reasoning")
        p160 = shot(page, "GIFIC-160")
        record(
            "GIFIC-160",
            "Bug: Reasoning None is kept when switching to",
            "BLOCKED",
            f"reasoning_ui={reasoning}; mutate+save not executed",
            p160,
            [
                f"Model Reasoning UI visible (read-only): {reasoning}",
                "Bug repro needs: set None → switch to reasoning-required model → Save → run call.",
                "Mutating customer agent config forbidden — still BLOCKED.",
            ],
        )

        # Optional: quick smoke that Test still starts (platform healthy)
        overlay(page, "Smoke: Test session still starts", "SMOKE")
        goto(page, f"/organization/{BW_ORG}/agent/{BW_REGENCY}/test")
        started = ensure_call_started(page)
        time.sleep(2)
        m = re.search(r"\bCall\s+([0-9a-f]{16,})\b", body(page), re.I)
        smoke_sid = m.group(1) if m else None
        reply = say(page, "Hi, just a quick health check.")
        time.sleep(2)
        m = re.search(r"\bCall\s+([0-9a-f]{16,})\b", body(page), re.I)
        if m:
            smoke_sid = m.group(1)
        psmoke = shot(page, "SMOKE_test")
        record(
            "SMOKE-TEST",
            "Staging Test chat health check",
            "PASS" if started else "FAIL",
            f"started={started} sid={smoke_sid} reply_len={len(reply or '')}",
            psmoke,
            [
                f"Barwood Regency Test session started={started}",
                f"Session ID: {smoke_sid}",
                "Confirms staging Test path still works during continue run.",
            ],
            session_id=smoke_sid,
            bug=not started,
        )

        overlay(page, "Continue retest done — closing 5s")
        time.sleep(5)
        try:
            vpath = page.video.path() if page.video else None
        except Exception:
            vpath = None
        ctx.close()
        browser.close()

    videos = sorted(VID.glob("*.webm"), key=lambda p: p.stat().st_mtime, reverse=True)
    if videos:
        final = VID / f"FAILS_RETEST_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.webm"
        videos[0].replace(final)
        print("VIDEO", final, flush=True)

    # merge fail statuses into live results
    if (LIVE / "results.json").exists():
        live = json.loads((LIVE / "results.json").read_text())
        lby = {r["key"]: r for r in live["results"]}
        for r in RESULTS:
            if r["key"] == "SMOKE-TEST":
                continue
            prev = lby.get(r["key"], {})
            lby[r["key"]] = {
                **prev,
                "key": r["key"],
                "summary": r["summary"],
                "status": r["status"] if r["status"] != "BLOCKED" else "BLOCKED",
                "notes": f"[CONTINUE RETEST] {r['notes']}",
                "evidence": r.get("evidence") or prev.get("evidence"),
                "boxed": r.get("boxed"),
                "session_id": r.get("session_id") or prev.get("session_id"),
                "is_confirmed_bug": r.get("is_confirmed_bug", False),
                "at": r["at"],
            }
        results = list(lby.values())
        order = [x["key"] for x in live["results"]]
        results.sort(key=lambda x: order.index(x["key"]) if x["key"] in order else 999)
        cc = Counter(r["status"] for r in results)
        live.update({"results": results, "counts": dict(cc), "at": datetime.now(timezone.utc).isoformat()})
        (LIVE / "results.json").write_text(json.dumps(live, indent=2))
        ll = [
            "# LIVE — All Peer Reviews tickets",
            "",
            f"**Updated (UTC):** {live['at']}",
            "",
            f"- Done: **{len(results)} / {len(results)}**",
            f"- PASS: **{cc.get('PASS',0)}** · FAIL: **{cc.get('FAIL',0)}** · PARTIAL: **{cc.get('PARTIALLY_VERIFIED',0)}** · BLOCKED: **{cc.get('BLOCKED',0)}** · N/A: **{cc.get('NOT_APPLICABLE',0)}**",
            f"- Confirmed product bugs: **{sum(1 for r in results if r.get('is_confirmed_bug'))}**",
            "",
            "| # | Jira | Summary | Status | Session ID | Evidence | Notes |",
            "|---|------|---------|--------|------------|----------|-------|",
        ]
        for i, r in enumerate(results, 1):
            ll.append(
                f"| {i} | {r['key']} | {(r.get('summary') or '')[:45]} | **{r['status']}** | `{r.get('session_id') or '—'}` | {r.get('boxed') or r.get('evidence') or '—'} | {(r.get('notes') or '').replace('|','/')[:80]} |"
            )
        ll += ["", "**Remaining:** 0", "", "See also: `../fails_retest/FAILS_RETEST.md`", ""]
        (LIVE / "LIVE_ALL_TICKETS.md").write_text("\n".join(ll) + "\n")

    print(json.dumps({r["key"]: r["status"] for r in RESULTS}, indent=2))


if __name__ == "__main__":
    main()
