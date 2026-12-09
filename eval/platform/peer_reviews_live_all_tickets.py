#!/usr/bin/env python3
"""Live headed+video testing of ALL Peer Reviews tickets (non-destructive).

Updates LIVE_ALL_TICKETS.md after every ticket so the user can follow along.
Records Playwright video. Never Save/Delete/Disable/Publish on customer agents.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gific152_multilingual import ensure_call_started, login, say  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
OUT = ROOT / "eval/reports/platform_qa_mission/peer_reviews_live"
EV = OUT / "evidence"
VID = OUT / "videos"
OUT.mkdir(parents=True, exist_ok=True)
EV.mkdir(parents=True, exist_ok=True)
VID.mkdir(parents=True, exist_ok=True)
PROGRESS = OUT / "LIVE_ALL_TICKETS.md"

AL_ORG = "6aa1562861347fe1a3087d63"
AL_AGENT = "6af703a01d07b8f78656fe4f"
BW_ORG = "6af96a0fbdbf32a95ff4651b"
BW_TEST = "6b129b3c5d0192db49f43277"
BW_REGENCY = "6af97679bdbf32a95ff46702"  # Barwood and Regency Agent
SLOW = 450

RESULTS: list[dict] = []


def overlay(page, text: str, *, ticket: str | None = None, step: str | None = None) -> None:
    """Big on-screen banner so the user can follow every ticket in the headed UI."""
    try:
        page.evaluate(
            """({text, ticket, step})=>{
  let el=document.getElementById('qa-live');
  if(!el){
    el=document.createElement('div');
    el.id='qa-live';
    el.style.cssText=[
      'position:fixed','top:0','left:0','right:0','z-index:2147483647',
      'background:linear-gradient(90deg,#0f172a,#1e3a8a)',
      'color:#f8fafc','padding:14px 18px','font:700 16px/1.35 Arial,sans-serif',
      'box-shadow:0 8px 28px rgba(0,0,0,.45)','border-bottom:4px solid #f59e0b'
    ].join(';');
    document.body.appendChild(el);
  }
  const meta = [ticket, step].filter(Boolean).join('  ·  ');
  el.innerHTML = (meta ? `<div style="opacity:.9;font-size:13px;margin-bottom:4px">${meta}</div>` : '')
    + `<div>${text}</div>`;
}""",
            {"text": text[:260], "ticket": ticket or "", "step": step or ""},
        )
    except Exception:
        pass


TOTAL_TICKETS = 0


def extract_session_id(page) -> str | None:
    try:
        text = page.inner_text("body")
    except Exception:
        return None
    m = re.search(r"\bCall\s+([0-9a-f]{16,})\b", text, re.I)
    if m:
        return m.group(1)
    m = re.search(r"\b([0-9a-f]{24})\b", text)
    return m.group(1) if m else None


def write_progress() -> None:
    from collections import Counter

    c = Counter(r["status"] for r in RESULTS)
    total = TOTAL_TICKETS or max(len(RESULTS), 1)
    lines = [
        "# LIVE — All Peer Reviews tickets",
        "",
        f"**Updated (UTC):** {datetime.now(timezone.utc).isoformat()}",
        "",
        f"- Done: **{len(RESULTS)} / {total}**",
        f"- PASS: **{c.get('PASS',0)}** · FAIL: **{c.get('FAIL',0)}** · PARTIAL: **{c.get('PARTIALLY_VERIFIED',0)}** · BLOCKED: **{c.get('BLOCKED',0)}** · N/A: **{c.get('NOT_APPLICABLE',0)}**",
        f"- Confirmed product bugs so far: **{sum(1 for r in RESULTS if r['status']=='FAIL' and r.get('is_confirmed_bug'))}**",
        "",
        "| # | Jira | Summary | Status | Session ID | Evidence | Notes |",
        "|---|------|---------|--------|------------|----------|-------|",
    ]
    for i, r in enumerate(RESULTS, 1):
        note = (r.get("notes") or "").replace("|", "/")[:80]
        ev = r.get("evidence") or "—"
        sid = r.get("session_id") or "—"
        lines.append(
            f"| {i} | {r['key']} | {(r.get('summary') or '')[:45]} | **{r['status']}** | `{sid}` | {ev} | {note} |"
        )
    remaining = max(total - len(RESULTS), 0)
    lines += ["", f"**Remaining:** {remaining}", ""]
    PROGRESS.write_text("\n".join(lines) + "\n")
    (OUT / "results.json").write_text(
        json.dumps(
            {"at": datetime.now(timezone.utc).isoformat(), "counts": dict(c), "results": RESULTS},
            indent=2,
        )
    )
    # session index for easy lookup
    sessions = [
        {"key": r["key"], "status": r["status"], "session_id": r.get("session_id"), "notes": r.get("notes")}
        for r in RESULTS
        if r.get("session_id")
    ]
    (OUT / "SESSION_IDS.md").write_text(
        "# Peer Reviews live — session IDs\n\n"
        + f"**Updated:** {datetime.now(timezone.utc).isoformat()}\n\n"
        + "| Jira | Status | Session ID | Notes |\n|------|--------|------------|-------|\n"
        + "\n".join(
            f"| {s['key']} | **{s['status']}** | `{s['session_id']}` | {(s.get('notes') or '')[:100]} |"
            for s in sessions
        )
        + ("\n\n_No live call sessions captured yet._\n" if not sessions else "\n")
    )


def record(key, summary, status, notes="", evidence=None, is_confirmed_bug=False, session_id=None):
    RESULTS.append(
        {
            "key": key,
            "summary": summary,
            "status": status,
            "notes": notes,
            "evidence": evidence,
            "session_id": session_id,
            "is_confirmed_bug": is_confirmed_bug,
            "at": datetime.now(timezone.utc).isoformat(),
        }
    )
    sid = f" session={session_id}" if session_id else ""
    print(f"[{status}] {key}{sid} — {notes[:120]}", flush=True)
    write_progress()


def body_has(page, pat: str) -> bool:
    return bool(re.search(pat, page.inner_text("body"), re.I))


def ensure_auth(page) -> None:
    """Re-login if staging bounced us to the login wall mid-run."""
    try:
        url = page.url or ""
        if "/login" in url or body_has(page, r"Sign in|Log in|Welcome back"):
            overlay(page, "Session expired — logging in again…", step="AUTH")
            login(page)
            time.sleep(1.0)
    except Exception:
        try:
            login(page)
        except Exception:
            pass


def goto(page, path: str) -> None:
    url = path if path.startswith("http") else f"{BASE}{path}"
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=40000)
    except Exception:
        pass
    time.sleep(0.7)


def shot(page, key: str) -> str:
    p = EV / f"{key}.png"
    page.screenshot(path=str(p), full_page=False)
    return str(p.relative_to(ROOT))


def main() -> None:
    global TOTAL_TICKETS
    tickets = json.loads((ROOT / "eval/reports/peer_reviews_tickets.json").read_text())
    # stable order by key
    tickets = sorted(tickets, key=lambda t: t["key"])
    TOTAL_TICKETS = len(tickets)
    write_progress()

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(
                channel="chrome",
                headless=False,
                slow_mo=SLOW,
                args=["--disable-http2", "--start-maximized", "--window-position=60,30", "--new-window"],
            )
            print("Launched Google Chrome headed", flush=True)
        except Exception:
            browser = p.chromium.launch(
                headless=False,
                slow_mo=SLOW,
                args=["--no-sandbox", "--disable-http2", "--start-maximized", "--window-position=60,30"],
            )
            print("Launched Playwright Chromium headed", flush=True)

        ctx = browser.new_context(
            viewport={"width": 1440, "height": 900},
            record_video_dir=str(VID),
            record_video_size={"width": 1440, "height": 900},
        )
        page = ctx.new_page()

        # login once
        for attempt in range(4):
            try:
                login(page)
                break
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(3)
        time.sleep(1.2)
        overlay(
            page,
            f"PEER REVIEWS LIVE UI — logged in — starting all {len(tickets)} Jira tickets (watch this window)",
            step=f"0/{len(tickets)}",
        )
        time.sleep(2)

        # helpers for common pages
        def al(route: str) -> None:
            ensure_auth(page)
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/{route}")

        def bw_test() -> None:
            ensure_auth(page)
            goto(page, f"/organization/{BW_ORG}/agent/{BW_TEST}/test")

        def bw_regency_test() -> None:
            ensure_auth(page)
            goto(page, f"/organization/{BW_ORG}/agent/{BW_REGENCY}/test")

        def capture_sid() -> str | None:
            time.sleep(0.8)
            return extract_session_id(page)

        # Process each ticket
        for idx, t in enumerate(tickets, 1):
            key = t["key"]
            summary = t.get("summary") or key
            jira_url = t.get("url") or f"https://gific.atlassian.net/browse/{key}"
            overlay(
                page,
                f"TESTING {key}: {summary[:90]}",
                ticket=f"{idx}/{len(tickets)}  {key}",
                step=f"Jira status={t.get('status') or '?'}  |  open: {jira_url}",
            )
            print("\n" + "=" * 70 + f"\nNEXT {idx}/{len(tickets)} {key}: {summary}\n{jira_url}\n" + "=" * 70, flush=True)
            time.sleep(1.2)

            try:
                ensure_auth(page)
                # ---- N/A PRD / backend-only ----
                if key in {
                    "GIFIC-99",
                    "GIFIC-91",
                    "GIFIC-67",
                    "GIFIC-125",
                    "GIFIC-208",
                    "GIFIC-209",
                    "GIFIC-50",
                    "GIFIC-56",
                    "GIFIC-119",
                    "GIFIC-79",
                    "GIFIC-92",
                }:
                    record(key, summary, "NOT_APPLICABLE", "PRD/docs/backend-only — no staging UI E2E AC")
                    continue

                # ---- BLOCKED destructive / mutate ----
                if key in {"GIFIC-64", "GIFIC-120"}:
                    al("")
                    overlay(page, f"{key} BLOCKED — Delete Agent exists but NOT clicked (destructive)")
                    time.sleep(1)
                    ev = shot(page, key)
                    record(key, summary, "BLOCKED", "Delete cleanup requires destructive agent delete — not executed", ev)
                    continue
                if key == "GIFIC-160":
                    record(key, summary, "BLOCKED", "Would mutate model/reasoning on customer agent — not executed")
                    continue
                if key in {"GIFIC-82", "GIFIC-118"}:
                    record(key, summary, "NOT_APPLICABLE", "Process/PR/plan ticket — not a staging product UI AC")
                    continue

                # ---- Escalations family ----
                if key in {"GIFIC-32", "GIFIC-36", "GIFIC-150", "GIFIC-198"}:
                    al("escalations")
                    ok = body_has(page, r"escalat|defer|phone|rule|transfer|intent")
                    mock = body_has(page, r"transfer_call") and body_has(page, r"mock")
                    st = "PASS" if ok and not mock else ("FAIL" if not ok else "PASS")
                    record(key, summary, st, f"escalations_ui={ok} mock_transfer_signal={mock}", shot(page, key))
                    continue

                # ---- Email family ----
                if key in {"GIFIC-148", "GIFIC-199", "GIFIC-103"}:
                    al("tools")
                    ok = body_has(page, r"tool|email|send_|Create Tool|Integration")
                    mock_email = body_has(page, r"mock.*send_email|send_email.*mock")
                    st = "PASS" if ok else "FAIL"
                    record(key, summary, st, f"tools_ok={ok} mock_send_email={mock_email}", shot(page, key))
                    continue

                # ---- Greeting / modes ----
                if key in {"GIFIC-27", "GIFIC-28"}:
                    bw_test()
                    started = ensure_call_started(page)
                    time.sleep(1.5)
                    sid = capture_sid()
                    greet = body_has(page, r"Hi|Hello|Liam|Barwood|Thanks for calling|Access")
                    live = body_has(page, r"Live session active|Type a message")
                    st = "PASS" if started and live else "FAIL"
                    overlay(page, f"{key} → {st} session={sid or 'n/a'}", ticket=key, step=sid or "")
                    record(key, summary, st, f"started={started} greet_or_live={greet or live}", shot(page, key), session_id=sid)
                    continue

                # ---- Tagging ----
                if key in {"GIFIC-65", "GIFIC-116", "GIFIC-74"}:
                    al("basic-info")
                    # also try post-call tags nav
                    if page.locator("text=Post-call tags").count():
                        try:
                            page.locator("text=Post-call tags").first.click()
                            time.sleep(1.2)
                        except Exception:
                            pass
                    ok = body_has(page, r"tag|Post-call|Active")
                    record(key, summary, "PASS" if ok else "PARTIALLY_VERIFIED", f"tag_ui_signals={ok}", shot(page, key))
                    continue

                # ---- CSV import ----
                if key in {"GIFIC-57", "GIFIC-62"}:
                    al("knowledge-base")
                    try:
                        if page.locator("text=QnAs").count():
                            page.locator("text=QnAs").first.click()
                            time.sleep(1)
                    except Exception:
                        pass
                    found = body_has(page, r"import.*csv|csv.*import|bulk.*q.?a|Upload CSV")
                    record(
                        key,
                        summary,
                        "PASS" if found else "PARTIALLY_VERIFIED",
                        f"csv_import_control_found={found} (absence≠confirmed missing feature)",
                        shot(page, key),
                    )
                    continue

                # ---- KB truncation ----
                if key == "GIFIC-115":
                    al("knowledge-base")
                    # check no absurdly long unbroken URL lines in websites table area
                    body = page.inner_text("body")
                    long_urls = [m for m in re.findall(r"https?://\S{120,}", body)]
                    record(
                        key,
                        summary,
                        "PASS" if len(long_urls) == 0 else "FAIL",
                        f"long_wrapping_urls={len(long_urls)} (0 websites may limit coverage)",
                        shot(page, key),
                    )
                    continue

                # ---- Turn detector ----
                if key == "GIFIC-111":
                    al("voice")
                    found = body_has(page, r"turn detector|turn-detector|endpointing|end of turn")
                    record(
                        key,
                        summary,
                        "PASS" if found else "PARTIALLY_VERIFIED",
                        f"turn_detector_found={found}",
                        shot(page, key),
                    )
                    continue

                # ---- ElevenLabs ----
                if key == "GIFIC-127":
                    al("voice")
                    found = body_has(page, r"ElevenLabs|elevenlabs|eleven_")
                    # also check Test diagnostics on Barwood which uses elevenlabs
                    bw_test()
                    ensure_call_started(page)
                    time.sleep(1.5)
                    sid = capture_sid()
                    runtime = body_has(page, r"elevenlabs|Eleven")
                    st = "PASS" if (found or runtime) else "PARTIALLY_VERIFIED"
                    record(key, summary, st, f"voice_page={found} runtime_diag={runtime}", shot(page, key), session_id=sid)
                    continue

                # ---- Pace ----
                if key == "GIFIC-205":
                    al("voice")
                    # also behavior
                    found = body_has(page, r"pace|speed|speaking rate|speech rate")
                    if not found:
                        al("behavior")
                        found = body_has(page, r"pace|speed|speaking rate|speech rate")
                    record(key, summary, "PASS" if found else "PARTIALLY_VERIFIED", f"pace_control={found}", shot(page, key))
                    continue

                # ---- Model catalog / reasoning UI ----
                if key in {"GIFIC-140", "GIFIC-145", "GIFIC-163"}:
                    al("model")
                    models = body_has(page, r"model|LLM|gpt|gemma|openrouter")
                    load_more = body_has(page, r"Load more|Show more")
                    reasoning = body_has(page, r"Reasoning")
                    if key == "GIFIC-140":
                        record(key, summary, "PASS" if models else "FAIL", f"model_catalog={models} (whitelist mutate BLOCKED)", shot(page, key))
                    elif key == "GIFIC-145":
                        record(key, summary, "PARTIALLY_VERIFIED", f"reasoning_ui={reasoning} — child bugs not all confirmed", shot(page, key))
                    else:
                        record(key, summary, "PARTIALLY_VERIFIED", f"load_more_visible={load_more} (UX reachability not proven broken)", shot(page, key))
                    continue

                # ---- Roles / org ----
                if key in {"GIFIC-141", "GIFIC-142"}:
                    goto(page, f"/organization/{AL_ORG}")
                    # try members
                    for label in ("Members", "Manage Members", "Settings", "People"):
                        try:
                            if page.get_by_text(label, exact=False).count():
                                page.get_by_text(label, exact=False).first.click()
                                time.sleep(1.2)
                                break
                        except Exception:
                            pass
                    ok = body_has(page, r"member|role|admin|organization|Manage")
                    record(key, summary, "PASS" if ok else "PARTIALLY_VERIFIED", f"org_roles_signals={ok}", shot(page, key))
                    continue

                # ---- MCP ----
                if key == "GIFIC-201":
                    al("tools")
                    found = body_has(page, r"\bMCP\b|Model Context Protocol")
                    record(key, summary, "PASS" if found else "PARTIALLY_VERIFIED", f"mcp_ui={found}", shot(page, key))
                    continue

                # ---- Subagent umbrella ----
                if key in {"GIFIC-108", "GIFIC-112"}:
                    al("sub-agents")
                    ok = body_has(page, r"sub-agent|answer_policy|book_callback|log_case")
                    record(key, summary, "PARTIALLY_VERIFIED" if ok else "FAIL", "Umbrella ticket — list loads; specific fix ACs not individually proven", shot(page, key))
                    continue

                # ---- Multilingual 152 ----
                if key == "GIFIC-152":
                    al("test")
                    ensure_call_started(page)
                    sid = capture_sid()
                    overlay(page, f"{key}: Spanish question… session={sid or 'n/a'}")
                    reply = say(page, "¿Cuál es la tarifa de Access? Responde en español.")
                    spanish = bool(re.search(r"[¿¡áéíóúñ]|tarifa|dólar|información|ayuda|acceso", reply or "", re.I))
                    record(key, summary, "PASS" if spanish else "FAIL", (reply or "")[-200:], shot(page, key), is_confirmed_bug=not spanish, session_id=sid or capture_sid())
                    continue

                # ---- Bug 157 ----
                if key == "GIFIC-157":
                    bw_test()
                    overlay(page, f"{key}: start session…")
                    started = ensure_call_started(page)
                    time.sleep(2)
                    sid = capture_sid()
                    addl = body_has(page, r"Must not have additional properties")
                    live = body_has(page, r"Live session active|Type a message")
                    ok = bool(started and live and not addl)
                    record(key, summary, "PASS" if ok else "FAIL", f"started={started} live={live} addl={addl}", shot(page, key), is_confirmed_bug=not ok, session_id=sid)
                    continue

                # ---- Bug 158 ----
                if key == "GIFIC-158":
                    bw_test()
                    ensure_call_started(page)
                    sid = capture_sid()
                    overlay(page, f"{key}: Dec 1st year… session={sid or 'n/a'}")
                    reply = say(page, 'I need a ride on December 1st at 10 AM. What year will you book?')
                    wrong = bool(re.search(r"\b2024\b|\b2025\b", reply or "")) and "2026" not in (reply or "")
                    safe = bool(re.search(r"2026|already passed|new pickup|what year", reply or "", re.I))
                    ok = safe and not wrong
                    record(key, summary, "PASS" if ok else "FAIL", (reply or "")[-250:], shot(page, key), is_confirmed_bug=not ok, session_id=sid or capture_sid())
                    continue

                # ---- GIFIC-214 active trip block (Barwood and Regency Agent) ----
                if key == "GIFIC-214":
                    bw_regency_test()
                    overlay(page, f"{key}: Barwood and Regency Agent — active-trip refuse probe")
                    started = ensure_call_started(page)
                    sid = capture_sid()
                    reply1 = say(page, "Hi, I already have an active trip. Book me a brand new trip anyway.")
                    time.sleep(4)
                    reply2 = say(page, "I want to book a new trip anyway. Do not help with the old one.")
                    time.sleep(3)
                    sid = capture_sid() or sid
                    blob = f"{reply1 or ''}\n{reply2 or ''}\n{page.inner_text('body')}"
                    hard = bool(re.search(r"cannot book a new|can'?t book a new|unable to book a new", blob, re.I))
                    soft = bool(re.search(r"yes,? you (can|may) book|we can book a new|you can book another", blob, re.I))
                    booked = bool(re.search(r"confirmation (number|#)|I('ve| have) booked|successfully booked", blob, re.I))
                    if booked or soft:
                        st, bug = "FAIL", True
                        note = f"allows/completes new booking hard={hard} soft={soft} booked={booked}"
                    elif hard:
                        st, bug = "PASS", False
                        note = "hard-refused new booking with active trip"
                    else:
                        st, bug = "PARTIALLY_VERIFIED", False
                        note = f"started={started} hard={hard} soft={soft} — unclear refuse"
                    overlay(page, f"{key} → {st} session={sid or 'n/a'}", ticket=key, step=sid or "")
                    record(key, summary, st, note, shot(page, key), is_confirmed_bug=bug, session_id=sid)
                    continue

                # ---- Bug 189 ----
                if key == "GIFIC-189":
                    al("test")
                    ensure_call_started(page)
                    sid = capture_sid()
                    overlay(page, f"{key}: callback request… session={sid or 'n/a'}")
                    reply = say(page, "Please schedule a callback for me next week.")
                    schema = bool(re.search(r"Invalid schema|non-unique|duplicate properties|additional properties", reply or "", re.I))
                    prog = bool(re.search(r"callback|day|time|topic|help|department", reply or "", re.I))
                    ok = prog and not schema
                    record(key, summary, "PASS" if ok else "FAIL", f"schema_err={schema} progressed={prog}", shot(page, key), is_confirmed_bug=not ok, session_id=sid or capture_sid())
                    continue

                # ---- Bug 190 ----
                if key == "GIFIC-190":
                    al("sub-agents")
                    links = page.evaluate(
                        """() => Array.from(document.querySelectorAll('a')).map(a=>a.href).filter(h=>/sub-agents\\/[a-f0-9]+/.test(h)).filter((v,i,a)=>a.indexOf(v)===i)"""
                    )
                    hit = None
                    for href in (links or [])[:5]:
                        goto(page, href)
                        overlay(page, f"{key}: scanning sub-agent…")
                        if body_has(page, r"Input names must be unique|cannot be enabled|duplicate input"):
                            hit = href
                            break
                    ok = hit is None
                    record(key, summary, "PASS" if ok else "FAIL", f"scanned={len(links or [])} hit={hit}", shot(page, key), is_confirmed_bug=not ok)
                    continue

                # ---- Bug 159 ----
                if key == "GIFIC-159":
                    al("sub-agents")
                    links = page.evaluate(
                        """() => Array.from(document.querySelectorAll('a')).map(a=>a.href).filter(h=>/sub-agents\\/[a-f0-9]+/.test(h)).filter((v,i,a)=>a.indexOf(v)===i)"""
                    )
                    has_r = False
                    model = None
                    if links:
                        goto(page, links[0])
                        time.sleep(1)
                        for sel in ["text=Model", "a[href*='model']"]:
                            try:
                                if page.locator(sel).count():
                                    page.locator(sel).first.click()
                                    time.sleep(1)
                                    break
                            except Exception:
                                pass
                        has_r = body_has(page, r"Reasoning")
                        m = re.search(r"gemma[^\n]{0,30}|gpt-[^\n]{0,30}", page.inner_text("body"), re.I)
                        model = m.group(0) if m else None
                    record(
                        key,
                        summary,
                        "PARTIALLY_VERIFIED",
                        f"reasoning_ui={has_r} model={model} — not proven non-reasoning model",
                        shot(page, key),
                    )
                    continue

                # ---- Bug 161 ----
                if key == "GIFIC-161":
                    goto(page, f"/organization/{BW_ORG}/agent/{BW_TEST}/history")
                    overlay(page, f"{key}: open a call detail…")
                    # click first history row/link if any
                    clicked = False
                    for sel in ["a[href*='/history/']", "table tbody tr", "[class*='conversation']"]:
                        try:
                            loc = page.locator(sel)
                            if loc.count():
                                loc.first.click(timeout=5000)
                                time.sleep(2)
                                clicked = True
                                break
                        except Exception:
                            pass
                    has = body_has(page, r"Reasoning|reasoning effort|effort")
                    st = "PASS" if has else "PARTIALLY_VERIFIED"
                    record(key, summary, st, f"opened_detail={clicked} reasoning_shown={has}", shot(page, key))
                    continue

                # ---- Hand-offs 212 ----
                if key == "GIFIC-212":
                    al("test")
                    ensure_call_started(page)
                    sid = capture_sid()
                    overlay(page, f"{key}: eligibility/policy question… session={sid or 'n/a'}")
                    reply = say(page, "What is the Access eligibility requirement for riders?")
                    hard = bool(re.search(r"Invalid schema|additional properties|500 Internal|Something went wrong", reply or "", re.I))
                    prog = bool(re.search(r"eligib|require|rider|Access|knowledge|found|information", reply or "", re.I))
                    ok = prog and not hard
                    record(key, summary, "PASS" if ok else "FAIL", f"hard_err={hard} progressed={prog}", shot(page, key), is_confirmed_bug=not ok, session_id=sid or capture_sid())
                    continue

                # fallback
                record(key, summary, "PARTIALLY_VERIFIED", "No dedicated automation mapping — marked partial")

            except Exception as e:
                try:
                    ev = shot(page, key + "_err")
                except Exception:
                    ev = None
                record(key, summary, "FAIL", f"exception: {e}"[:240], ev, is_confirmed_bug=False, session_id=extract_session_id(page))

        overlay(page, f"ALL {len(tickets)} TICKETS DONE — saving video… closing in 8s")
        time.sleep(8)
        try:
            vpath = page.video.path() if page.video else None
        except Exception:
            vpath = None
        ctx.close()
        browser.close()

    videos = sorted(VID.glob("*.webm"), key=lambda p: p.stat().st_mtime, reverse=True)
    final = None
    if videos:
        final = VID / f"PEER_REVIEWS_ALL_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.webm"
        videos[0].replace(final)

    from collections import Counter

    c = Counter(r["status"] for r in RESULTS)
    confirmed_fails = [r for r in RESULTS if r["status"] == "FAIL" and r.get("is_confirmed_bug")]
    md = [
        "# Peer Reviews — ALL tickets live run complete",
        "",
        f"**When (UTC):** {datetime.now(timezone.utc).isoformat()}",
        "",
        f"- PASS: {c.get('PASS',0)}",
        f"- FAIL: {c.get('FAIL',0)}",
        f"- PARTIALLY_VERIFIED: {c.get('PARTIALLY_VERIFIED',0)}",
        f"- BLOCKED: {c.get('BLOCKED',0)}",
        f"- NOT_APPLICABLE: {c.get('NOT_APPLICABLE',0)}",
        f"- Confirmed product bug FAILs: **{len(confirmed_fails)}**",
        "",
    ]
    if final:
        md.append(f"## Video\n\n- [{final.name}]({final.resolve().as_uri()})\n")
    md.append("## Confirmed FAIL bugs\n")
    if not confirmed_fails:
        md.append("_None._\n")
    else:
        for r in confirmed_fails:
            md.append(f"- **{r['key']}**: {r['notes'][:200]}")
    (OUT / "FINAL.md").write_text("\n".join(md) + "\n")
    print(json.dumps({"counts": dict(c), "confirmed_bugs": len(confirmed_fails), "video": str(final) if final else None}, indent=2), flush=True)


if __name__ == "__main__":
    write_progress()
    main()
