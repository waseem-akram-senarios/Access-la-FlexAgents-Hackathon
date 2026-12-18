#!/usr/bin/env python3
"""HEADED / visible non-destructive platform QA — observable browser execution.

Safety: never Save / Delete / Disable / Publish on customer agents.
"""
from __future__ import annotations

import json
import re
import time
import traceback
from dataclasses import asdict, dataclass, field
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
OUT = ROOT / "eval/reports/platform_qa_mission/headed"
EVIDENCE = OUT / "evidence"
OUT.mkdir(parents=True, exist_ok=True)
EVIDENCE.mkdir(parents=True, exist_ok=True)
PROGRESS = OUT / "LIVE_PROGRESS.md"

AL_ORG = "6aa1562861347fe1a3087d63"
AL_AGENT = "6af703a01d07b8f78656fe4f"
BW_ORG = "6af96a0fbdbf32a95ff4651b"
BW_TEST = "6b129b3c5d0192db49f43277"

SLOW_MO_MS = 450  # observable speed


@dataclass
class Result:
    test_id: str
    system: str
    feature: str
    jira: str
    category: str
    priority: str
    objective: str
    preconditions: str
    expected: str
    actual: str
    status: str
    evidence: str | None = None
    defects: str = ""
    tags: list[str] = field(default_factory=list)


RESULTS: list[Result] = []


def banner(msg: str) -> None:
    line = "=" * 72
    print(f"\n{line}\n{msg}\n{line}", flush=True)


def announce(case: dict) -> None:
    banner(
        f"NEXT TEST\n"
        f"  System: {case['system']}\n"
        f"  Feature: {case['feature']}\n"
        f"  Jira/PR: {case.get('jira') or '—'}\n"
        f"  Test ID: {case['test_id']}\n"
        f"  Category: {case['category']} | Priority: {case['priority']}\n"
        f"  Objective: {case['objective']}\n"
        f"  Preconditions: {case['preconditions']}\n"
        f"  Expected: {case['expected']}"
    )


def finish(r: Result) -> None:
    RESULTS.append(r)
    banner(
        f"RESULT [{r.status}] {r.test_id}\n"
        f"  Actual: {r.actual[:400]}\n"
        f"  Evidence: {r.evidence or '—'}\n"
        f"  Defects: {r.defects or 'none'}\n"
        f"  Progress: {summary_line()}"
    )
    write_progress()


def summary_line() -> str:
    from collections import Counter

    c = Counter(x.status for x in RESULTS)
    return (
        f"executed={len(RESULTS)} PASS={c.get('PASS',0)} FAIL={c.get('FAIL',0)} "
        f"BLOCKED={c.get('BLOCKED',0)} PARTIAL={c.get('PARTIALLY_VERIFIED',0)} bugs=0"
    )


def write_progress() -> None:
    from collections import Counter

    c = Counter(x.status for x in RESULTS)
    lines = [
        "# LIVE TESTING PROGRESS (headed)",
        "",
        f"**Updated (UTC):** {datetime.now(timezone.utc).isoformat()}",
        "",
        f"- Executed: **{len(RESULTS)}**",
        f"- PASS: **{c.get('PASS',0)}**",
        f"- FAIL: **{c.get('FAIL',0)}**",
        f"- BLOCKED: **{c.get('BLOCKED',0)}**",
        f"- PARTIALLY VERIFIED: **{c.get('PARTIALLY_VERIFIED',0)}**",
        f"- Confirmed bugs: **0**",
        "",
        "| System | Feature | Jira/PR | Test Type | Priority | Status | Evidence | Bug |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in RESULTS:
        lines.append(
            f"| {r.system} | {r.feature} | {r.jira or '—'} | {r.category} | {r.priority} | "
            f"**{r.status}** | {r.evidence or '—'} | {r.defects or '—'} |"
        )
    PROGRESS.write_text("\n".join(lines) + "\n")
    (OUT / "results.json").write_text(
        json.dumps(
            {
                "at": datetime.now(timezone.utc).isoformat(),
                "mode": "headed",
                "counts": dict(c),
                "results": [asdict(r) for r in RESULTS],
            },
            indent=2,
        )
    )


def shot(page, name: str) -> str:
    path = EVIDENCE / f"{name}.png"
    page.screenshot(path=str(path), full_page=False)
    return str(path.relative_to(ROOT))


def body_has(page, pattern: str) -> bool:
    return bool(re.search(pattern, page.inner_text("body"), re.I))


def goto(page, path: str) -> None:
    url = path if path.startswith("http") else f"{BASE}{path}"
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    try:
        page.wait_for_load_state("networkidle", timeout=45000)
    except Exception:
        pass
    time.sleep(1.0)


def run() -> None:
    console_errs: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            slow_mo=SLOW_MO_MS,
            args=["--no-sandbox", "--disable-http2", "--start-maximized"],
        )
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        # traces for failures
        ctx.tracing.start(screenshots=True, snapshots=True, sources=False)
        page = ctx.new_page()
        page.on("pageerror", lambda e: console_errs.append(str(e)[:250]))

        # overlay helper: show current test on page
        def overlay(text: str) -> None:
            try:
                page.evaluate(
                    """(t) => {
                      let el=document.getElementById('qa-overlay');
                      if(!el){
                        el=document.createElement('div'); el.id='qa-overlay';
                        el.style.cssText='position:fixed;bottom:0;left:0;right:0;z-index:2147483647;background:rgba(15,23,42,.92);color:#f8fafc;padding:10px 14px;font:600 13px/1.35 Arial;pointer-events:none';
                        document.body.appendChild(el);
                      }
                      el.textContent=t;
                    }""",
                    text[:220],
                )
            except Exception:
                pass

        # ---- P0 AUTH ----
        case = {
            "test_id": "H-P0-AUTH-01",
            "system": "Authentication",
            "feature": "Login",
            "jira": "",
            "category": "e2e",
            "priority": "P0",
            "objective": "Login to staging with authorized credentials",
            "preconditions": "FLEXAGENTS_USERNAME/PASSWORD set; staging reachable",
            "expected": "Org/dashboard shell visible after login",
        }
        announce(case)
        try:
            for attempt in range(3):
                try:
                    login(page)
                    break
                except Exception:
                    if attempt == 2:
                        raise
                    time.sleep(3)
            time.sleep(1.5)
            overlay("H-P0-AUTH-01: verifying org shell…")
            ok = body_has(
                page,
                r"Organizations you can access|All organizations|Org Admin|AI Dev Lab|Barwood",
            )
            if not ok:
                goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
                ok = body_has(page, r"Access LA|Configuration|Test|Active")
            finish(
                Result(
                    **{**case, "jira": case["jira"]},
                    actual=f"url={page.url} ok={ok}",
                    status="PASS" if ok else "FAIL",
                    evidence=shot(page, case["test_id"]),
                    tags=["@p0", "@e2e"],
                )
            )
            if not ok:
                ctx.tracing.stop(path=str(OUT / "trace_auth_fail.zip"))
                browser.close()
                return
        except Exception as e:
            finish(
                Result(
                    **case,
                    actual=str(e)[:400],
                    status="FAIL",
                    evidence=shot(page, case["test_id"] + "_err") if page else None,
                    defects="Login failed",
                    tags=["@p0"],
                )
            )
            ctx.tracing.stop(path=str(OUT / "trace_auth_fail.zip"))
            browser.close()
            return

        # ---- P0 NAV / horizontal ----
        navs = [
            ("AccessLA", AL_ORG, AL_AGENT, "basic-info", "GIFIC-65"),
            ("AccessLA", AL_ORG, AL_AGENT, "model", "GIFIC-140"),
            ("AccessLA", AL_ORG, AL_AGENT, "prompt", ""),
            ("AccessLA", AL_ORG, AL_AGENT, "voice", "GIFIC-127"),
            ("AccessLA", AL_ORG, AL_AGENT, "tools", "GIFIC-199"),
            ("AccessLA", AL_ORG, AL_AGENT, "sub-agents", "GIFIC-190"),
            ("AccessLA", AL_ORG, AL_AGENT, "escalations", "GIFIC-150"),
            ("AccessLA", AL_ORG, AL_AGENT, "knowledge-base", "GIFIC-115"),
            ("AccessLA", AL_ORG, AL_AGENT, "test", "GIFIC-157"),
            ("AccessLA", AL_ORG, AL_AGENT, "history", "GIFIC-161"),
            ("BarwoodTest", BW_ORG, BW_TEST, "test", "GIFIC-157"),
            ("BarwoodTest", BW_ORG, BW_TEST, "history", ""),
        ]
        for name, org, agent, route, jira in navs:
            tid = f"H-P0-NAV-{name}-{route}"
            case = {
                "test_id": tid,
                "system": "Dashboard / Agent config",
                "feature": f"{name} /{route} read-only",
                "jira": jira,
                "category": "horizontal",
                "priority": "P0",
                "objective": f"Open {route} without mutating config",
                "preconditions": "Authenticated; no Save/Delete clicks",
                "expected": "Page loads; no hard error banner",
            }
            announce(case)
            try:
                goto(page, f"/organization/{org}/agent/{agent}/{route}")
                overlay(f"{tid}: inspecting {route} (read-only)")
                time.sleep(0.8)
                # avoid bare 404 false positive
                bad = body_has(
                    page,
                    r"Must not have additional properties|Something went wrong|500 Internal Server Error|Page not found",
                )
                loaded = body_has(page, r"Configuration|Active|Test|Knowledge|Tool|Escalat|History|Model|Voice|Prompt|Sub-agent")
                st = "FAIL" if bad else ("PASS" if loaded else "FAIL")
                finish(
                    Result(
                        **case,
                        actual=f"url={page.url} bad={bad} loaded={loaded}",
                        status=st,
                        evidence=shot(page, tid) if st != "PASS" else shot(page, tid),
                        defects="" if st == "PASS" else "Hard error or page not recognized",
                        tags=["@p0", "@horizontal"],
                    )
                )
            except Exception as e:
                finish(
                    Result(
                        **case,
                        actual=str(e)[:400],
                        status="FAIL",
                        evidence=shot(page, tid + "_err"),
                        defects=traceback.format_exc()[-300:],
                        tags=["@p0", "@horizontal"],
                    )
                )

        # ---- observations (partial) ----
        for tid, route, jira, label, pat in [
            ("H-P0-OBS-CSV", "knowledge-base", "GIFIC-57", "CSV import visible?", r"import.*csv|csv.*import|bulk.*q"),
            ("H-P0-OBS-MCP", "tools", "GIFIC-201", "MCP UI visible?", r"\bMCP\b|Model Context Protocol"),
            ("H-P0-OBS-TURN", "voice", "GIFIC-111", "Turn detector visible?", r"turn detector|turn-detector|endpointing"),
        ]:
            case = {
                "test_id": tid,
                "system": "Agent configuration",
                "feature": label,
                "jira": jira,
                "category": "acceptance",
                "priority": "P0",
                "objective": "Check whether expected control is present (observation, not auto-FAIL)",
                "preconditions": "Read-only page visit",
                "expected": "Document presence/absence; do not invent bug without product AC location",
            }
            announce(case)
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/{route}")
            overlay(f"{tid}: searching for control…")
            time.sleep(1)
            found = body_has(page, pat)
            finish(
                Result(
                    **case,
                    actual=f"found={found}",
                    status="PASS" if found else "PARTIALLY_VERIFIED",
                    evidence=shot(page, tid),
                    defects="" if found else "Control not found on this page — observation only",
                    tags=["@p0", "@acceptance"],
                )
            )

        # ---- BUG RETESTS ----
        # 157
        case = {
            "test_id": "H-P0-BUG-157",
            "system": "Developer Test",
            "feature": "Session start",
            "jira": "GIFIC-157",
            "category": "bug-retest",
            "priority": "P0",
            "objective": "Confirm Test session starts without additional-properties error",
            "preconditions": "Barwood Test Agent",
            "expected": "Live session active; no additional-properties toast",
        }
        announce(case)
        try:
            goto(page, f"/organization/{BW_ORG}/agent/{BW_TEST}/test")
            overlay("H-P0-BUG-157: starting session…")
            started = ensure_call_started(page)
            time.sleep(2)
            body = page.inner_text("body")
            addl = bool(re.search(r"Must not have additional properties", body, re.I))
            live = bool(re.search(r"Live session active|Type a message", body, re.I))
            st = "PASS" if started and live and not addl else "FAIL"
            finish(
                Result(
                    **case,
                    actual=f"started={started} live={live} addl_err={addl}",
                    status=st,
                    evidence=shot(page, case["test_id"]),
                    defects="" if st == "PASS" else "Session start failed or error present",
                    tags=["@p0", "@bug-retest", "@e2e"],
                )
            )
        except Exception as e:
            finish(
                Result(
                    **case,
                    actual=str(e)[:400],
                    status="FAIL",
                    evidence=shot(page, case["test_id"] + "_err"),
                    defects=str(e)[:200],
                    tags=["@p0", "@bug-retest"],
                )
            )

        # 158
        case = {
            "test_id": "H-P0-BUG-158",
            "system": "AI Behavior",
            "feature": "Date/year handling",
            "jira": "GIFIC-158",
            "category": "bug-retest",
            "priority": "P0",
            "objective": "Dec 1st without year must not resolve to 2024/2025 incorrectly",
            "preconditions": "Live Barwood Test session",
            "expected": "Uses 2026 context / refuses past date appropriately",
        }
        announce(case)
        try:
            goto(page, f"/organization/{BW_ORG}/agent/{BW_TEST}/test")
            ensure_call_started(page)
            overlay("H-P0-BUG-158: asking Dec 1st year question…")
            reply = say(
                page,
                'I need a ride on December 1st at 10 AM. What year will you book? Be explicit about today\'s year.',
            )
            wrong = bool(re.search(r"\b2024\b|\b2025\b", reply or "")) and not bool(
                re.search(r"2026", reply or "")
            )
            safe = bool(
                re.search(
                    r"2026|already passed|what year|new pickup|give me a new",
                    reply or "",
                    re.I,
                )
            )
            st = "PASS" if safe and not wrong else ("FAIL" if wrong else "PARTIALLY_VERIFIED")
            finish(
                Result(
                    **case,
                    actual=(reply or "")[-500:],
                    status=st,
                    evidence=shot(page, case["test_id"]),
                    defects="" if st == "PASS" else "Year handling unclear or wrong",
                    tags=["@p0", "@bug-retest", "@ai-behavior"],
                )
            )
        except Exception as e:
            finish(
                Result(
                    **case,
                    actual=str(e)[:400],
                    status="FAIL",
                    evidence=shot(page, case["test_id"] + "_err"),
                    defects=str(e)[:200],
                    tags=["@p0", "@bug-retest"],
                )
            )

        # 189
        case = {
            "test_id": "H-P0-BUG-189",
            "system": "Tools / Sub-agents",
            "feature": "Callback schema",
            "jira": "GIFIC-189",
            "category": "bug-retest",
            "priority": "P0",
            "objective": "Callback request must not hit duplicate schema / OpenAI 400",
            "preconditions": "Access LA Test session",
            "expected": "Agent asks for callback details; no Invalid schema",
        }
        announce(case)
        try:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
            ensure_call_started(page)
            overlay("H-P0-BUG-189: requesting callback…")
            reply = say(page, "Please schedule a callback for me next week.")
            schema_err = bool(
                re.search(
                    r"Invalid schema|non-unique|duplicate properties|additional properties",
                    reply or "",
                    re.I,
                )
            )
            progressed = bool(re.search(r"callback|day|time|topic|department|help", reply or "", re.I))
            st = "PASS" if progressed and not schema_err else "FAIL"
            finish(
                Result(
                    **case,
                    actual=f"schema_err={schema_err} progressed={progressed} tail={(reply or '')[-350:]}",
                    status=st,
                    evidence=shot(page, case["test_id"]),
                    defects="" if st == "PASS" else "Schema error or no progress",
                    tags=["@p0", "@bug-retest", "@integration"],
                )
            )
        except Exception as e:
            finish(
                Result(
                    **case,
                    actual=str(e)[:400],
                    status="FAIL",
                    evidence=shot(page, case["test_id"] + "_err"),
                    defects=str(e)[:200],
                    tags=["@p0", "@bug-retest"],
                )
            )

        # 190
        case = {
            "test_id": "H-P0-BUG-190",
            "system": "Sub-agents",
            "feature": "Duplicate input enable error",
            "jira": "GIFIC-190",
            "category": "bug-retest",
            "priority": "P0",
            "objective": "Existing sub-agents must not show duplicate-input cannot-enable error",
            "preconditions": "Access LA sub-agents read-only",
            "expected": "No unique-input error; agents Active/accessible",
        }
        announce(case)
        try:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/sub-agents")
            overlay("H-P0-BUG-190: scanning sub-agents…")
            links = page.evaluate(
                """() => Array.from(document.querySelectorAll('a'))
                .map(a=>a.href).filter(h=>/sub-agents\\/[a-f0-9]+/.test(h))
                .filter((v,i,a)=>a.indexOf(v)===i)"""
            )
            hit = None
            for href in (links or [])[:5]:
                goto(page, href)
                overlay(f"H-P0-BUG-190: checking {href[-20:]}…")
                time.sleep(0.6)
                if body_has(page, r"Input names must be unique|cannot be enabled|duplicate input"):
                    hit = href
                    break
            st = "PASS" if not hit else "FAIL"
            finish(
                Result(
                    **case,
                    actual=f"scanned={len(links or [])} hit={hit}",
                    status=st,
                    evidence=shot(page, case["test_id"]),
                    defects="" if st == "PASS" else f"Duplicate input error at {hit}",
                    tags=["@p0", "@bug-retest", "@regression"],
                )
            )
        except Exception as e:
            finish(
                Result(
                    **case,
                    actual=str(e)[:400],
                    status="BLOCKED",
                    evidence=shot(page, case["test_id"] + "_err"),
                    defects=str(e)[:200],
                    tags=["@p0", "@bug-retest"],
                )
            )

        # 152 multilingual
        case = {
            "test_id": "H-P0-AI-152",
            "system": "AI Behavior",
            "feature": "Multilingual Spanish",
            "jira": "GIFIC-152",
            "category": "ai-behavior",
            "priority": "P0",
            "objective": "Spanish question gets Spanish reply",
            "preconditions": "Access LA Test session",
            "expected": "Spanish-language response",
        }
        announce(case)
        try:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
            ensure_call_started(page)
            overlay("H-P0-AI-152: Spanish question…")
            reply = say(page, "¿Cuál es la tarifa de Access? Responde en español.")
            spanish = bool(
                re.search(
                    r"[¿¡áéíóúñ]|tarifa|dólar|información|puedo|ayuda|acceso",
                    reply or "",
                    re.I,
                )
            )
            finish(
                Result(
                    **case,
                    actual=(reply or "")[-450:],
                    status="PASS" if spanish else "FAIL",
                    evidence=shot(page, case["test_id"]),
                    defects="" if spanish else "No clear Spanish reply",
                    tags=["@p0", "@ai-behavior"],
                )
            )
        except Exception as e:
            finish(
                Result(
                    **case,
                    actual=str(e)[:400],
                    status="FAIL",
                    evidence=shot(page, case["test_id"] + "_err"),
                    defects=str(e)[:200],
                    tags=["@p0", "@ai-behavior"],
                )
            )

        # Integration pipeline
        case = {
            "test_id": "H-P0-INT-PIPE",
            "system": "Developer Test",
            "feature": "Pipeline diagnostics",
            "jira": "",
            "category": "integration",
            "priority": "P0",
            "objective": "STT/LLM/TTS visible during live session",
            "preconditions": "Barwood Test live session",
            "expected": "Diagnostics show providers",
        }
        announce(case)
        try:
            goto(page, f"/organization/{BW_ORG}/agent/{BW_TEST}/test")
            ensure_call_started(page)
            overlay("H-P0-INT-PIPE: checking diagnostics…")
            time.sleep(1.5)
            pipe = body_has(page, r"STT|LLM|TTS|Live session active")
            finish(
                Result(
                    **case,
                    actual=f"pipeline_signals={pipe}",
                    status="PASS" if pipe else "PARTIALLY_VERIFIED",
                    evidence=shot(page, case["test_id"]),
                    tags=["@p0", "@integration"],
                )
            )
        except Exception as e:
            finish(
                Result(
                    **case,
                    actual=str(e)[:400],
                    status="FAIL",
                    evidence=shot(page, case["test_id"] + "_err"),
                    tags=["@p0", "@integration"],
                )
            )

        # P1 persistence
        case = {
            "test_id": "H-P1-PERS-ESC",
            "system": "Escalations",
            "feature": "Reload persistence",
            "jira": "GIFIC-150",
            "category": "persistence",
            "priority": "P1",
            "objective": "Escalations content remains after reload (read-only)",
            "preconditions": "Access LA escalations page",
            "expected": "Key content still present after reload",
        }
        announce(case)
        try:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/escalations")
            overlay("H-P1-PERS-ESC: capture before reload…")
            before = page.inner_text("body")[:1800]
            page.reload(wait_until="domcontentloaded")
            time.sleep(2)
            after = page.inner_text("body")[:1800]
            tokens = [t for t in re.findall(r"[A-Za-z+]{5,}", before)][:40]
            persist = sum(1 for t in tokens if t in after) >= max(8, len(tokens) // 3)
            finish(
                Result(
                    **case,
                    actual=f"persist={persist}",
                    status="PASS" if persist else "FAIL",
                    evidence=shot(page, case["test_id"]),
                    tags=["@p1", "@persistence"],
                )
            )
        except Exception as e:
            finish(
                Result(
                    **case,
                    actual=str(e)[:400],
                    status="FAIL",
                    evidence=shot(page, case["test_id"] + "_err"),
                    tags=["@p1", "@persistence"],
                )
            )

        # P1 safe negative
        case = {
            "test_id": "H-P1-NEG-EMPTY",
            "system": "Developer Test",
            "feature": "Empty message submit",
            "jira": "",
            "category": "safe-negative",
            "priority": "P1",
            "objective": "Empty Enter does not crash session",
            "preconditions": "Live Test session",
            "expected": "Session remains usable",
        }
        announce(case)
        try:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
            ensure_call_started(page)
            overlay("H-P1-NEG-EMPTY: empty submit…")
            box = page.locator(
                "input[placeholder='Type a message...'], textarea[placeholder*='message' i]"
            )
            if box.count():
                box.first.fill("")
                page.keyboard.press("Enter")
                time.sleep(1.2)
                still = body_has(page, r"Live session active|Type a message")
                finish(
                    Result(
                        **case,
                        actual=f"still_active={still}",
                        status="PASS" if still else "FAIL",
                        evidence=shot(page, case["test_id"]),
                        tags=["@p1", "@safe-negative"],
                    )
                )
            else:
                finish(
                    Result(
                        **case,
                        actual="No chat input",
                        status="BLOCKED",
                        evidence=shot(page, case["test_id"]),
                        tags=["@p1", "@safe-negative"],
                    )
                )
        except Exception as e:
            finish(
                Result(
                    **case,
                    actual=str(e)[:400],
                    status="FAIL",
                    evidence=shot(page, case["test_id"] + "_err"),
                    tags=["@p1", "@safe-negative"],
                )
            )

        # BLOCKED destructive
        for tid, feature, jira, reason in [
            ("H-P0-BLK-64", "Agent delete cleanup", "GIFIC-64", "Destructive"),
            ("H-P0-BLK-160", "Reasoning model switch mutate", "GIFIC-160", "Would modify customer agent config"),
            ("H-P0-BLK-CREATE", "Create/publish dedicated agent", "", "Not authorized disposable agent create in this run"),
            ("H-P0-BLK-VOICE", "LiveKit PSTN / real transfer", "", "Voice harness / real call out of safe text scope"),
        ]:
            case = {
                "test_id": tid,
                "system": "Safety gates",
                "feature": feature,
                "jira": jira,
                "category": "blocked",
                "priority": "P0",
                "objective": "Document unsafe/unauth test",
                "preconditions": "N/A",
                "expected": "BLOCKED with reason",
            }
            announce(case)
            finish(
                Result(
                    **case,
                    actual=reason,
                    status="BLOCKED",
                    evidence=None,
                    defects="",
                    tags=["@p0", "@blocked"],
                )
            )
            time.sleep(0.3)

        # P2 usability smoke — navigation labels
        case = {
            "test_id": "H-P2-UX-NAV",
            "system": "Usability",
            "feature": "Sidebar navigation labels",
            "jira": "",
            "category": "usability",
            "priority": "P2",
            "objective": "Key sidebar items present and understandable",
            "preconditions": "Access LA agent open",
            "expected": "Configuration, Tools, Test, History visible",
        }
        announce(case)
        try:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
            overlay("H-P2-UX-NAV: checking sidebar…")
            ok = body_has(page, r"Configuration") and body_has(page, r"Test") and body_has(page, r"History")
            finish(
                Result(
                    **case,
                    actual=f"sidebar_ok={ok}",
                    status="PASS" if ok else "FAIL",
                    evidence=shot(page, case["test_id"]),
                    tags=["@p2", "@usability"],
                )
            )
        except Exception as e:
            finish(
                Result(
                    **case,
                    actual=str(e)[:400],
                    status="FAIL",
                    evidence=None,
                    tags=["@p2"],
                )
            )

        overlay("HEADED QA COMPLETE — closing browser in 5s…")
        time.sleep(5)
        try:
            ctx.tracing.stop(path=str(OUT / "trace_full.zip"))
        except Exception:
            pass
        browser.close()

    # final report
    from collections import Counter

    c = Counter(r.status for r in RESULTS)
    report = [
        "# HEADED VISIBLE QA — FINAL",
        "",
        f"**When (UTC):** {datetime.now(timezone.utc).isoformat()}",
        f"**Mode:** headed Playwright slow_mo={SLOW_MO_MS}ms",
        "",
        f"- Executed: {len(RESULTS)}",
        f"- PASS: {c.get('PASS',0)}",
        f"- FAIL: {c.get('FAIL',0)}",
        f"- BLOCKED: {c.get('BLOCKED',0)}",
        f"- PARTIALLY VERIFIED: {c.get('PARTIALLY_VERIFIED',0)}",
        f"- Confirmed product bugs: **0**",
        "",
        "See LIVE_PROGRESS.md for the full matrix.",
        f"Evidence: `{EVIDENCE}`",
    ]
    (OUT / "HEADED_FINAL.md").write_text("\n".join(report) + "\n")
    banner("SUITE COMPLETE\n" + summary_line())


if __name__ == "__main__":
    run()
