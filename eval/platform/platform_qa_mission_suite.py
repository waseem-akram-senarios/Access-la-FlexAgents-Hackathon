#!/usr/bin/env python3
"""Non-destructive P0/P1 platform QA suite for FlexAgents staging.

Safety: login + navigate + Test chat only. Never click Save/Delete/Disable/Publish
on customer agents. Never mutate configuration.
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
EVIDENCE = ROOT / "eval/reports/platform_qa_mission/evidence"
EVIDENCE.mkdir(parents=True, exist_ok=True)

# Agents
AL_ORG = "6aa1562861347fe1a3087d63"
AL_AGENT = "6af703a01d07b8f78656fe4f"  # Access LA Jenny — config READ ONLY
BW_ORG = "6af96a0fbdbf32a95ff4651b"
BW_TEST = "6b129b3c5d0192db49f43277"  # Barwood Test Agent — primary chat
AMELIA = "6af97679bdbf32a95ff46702"
ANA_ORG = "6af9699dbdbf32a95ff46515"
ANA_AGENT = "6af96f45bdbf32a95ff46533"
NEO_ORG = "6af72a3c4431b640e6041707"
NEO_AGENT = "6af72aab4431b640e6041709"


@dataclass
class Result:
    test_id: str
    title: str
    tags: list[str]
    jira: list[str]
    module: str
    priority: str
    status: str  # PASS FAIL BLOCKED NOT_APPLICABLE PARTIALLY_VERIFIED
    expected: str
    actual: str
    evidence: str | None = None
    errors: list[str] = field(default_factory=list)
    category: str = ""


RESULTS: list[Result] = []


def shot(page, name: str) -> str:
    path = EVIDENCE / f"{name}.png"
    page.screenshot(path=str(path), full_page=False)
    return str(path.relative_to(ROOT))


def record(**kwargs) -> Result:
    r = Result(**kwargs)
    RESULTS.append(r)
    print(f"[{r.status}] {r.test_id} — {r.title}")
    return r


def goto(page, path: str, timeout: int = 120000) -> None:
    url = path if path.startswith("http") else f"{BASE}{path}"
    page.goto(url, wait_until="networkidle", timeout=timeout)
    time.sleep(1.2)


def body_has(page, pattern: str) -> bool:
    return bool(re.search(pattern, page.inner_text("body"), re.I))


def run_suite() -> dict:
    console_errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True, args=["--no-sandbox", "--disable-http2"]
        )
        ctx = browser.new_context(viewport={"width": 1440, "height": 1100})
        page = ctx.new_page()
        page.on(
            "pageerror",
            lambda e: console_errors.append(str(e)[:300]),
        )
        page.on(
            "console",
            lambda m: console_errors.append(m.text[:300])
            if m.type == "error"
            else None,
        )

        # ---------- AUTH ----------
        try:
            # Retry login on transient connection resets
            last_err = None
            for attempt in range(4):
                try:
                    login(page)
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    time.sleep(3 + attempt)
            if last_err:
                raise last_err
            # SPA may keep /login in the URL briefly while showing org shell
            time.sleep(2)
            ok = body_has(
                page,
                r"Organizations you can access|All organizations|Org Admin|Waseem|Barwood|AI Dev Lab",
            )
            if not ok:
                goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
                ok = body_has(page, r"Access LA|Test|Configuration|Active")
            record(
                test_id="P0-AUTH-01",
                title="Login with authorized staging credentials",
                tags=["@p0", "@e2e", "@acceptance"],
                jira=[],
                module="Authentication",
                priority="P0",
                category="acceptance",
                status="PASS" if ok else "FAIL",
                expected="Authenticated session reaches dashboard shell",
                actual=f"url={page.url} ok={ok}",
                evidence=shot(page, "P0-AUTH-01"),
            )
            if not ok:
                browser.close()
                return finalize(console_errors)
        except Exception as e:
            record(
                test_id="P0-AUTH-01",
                title="Login with authorized staging credentials",
                tags=["@p0", "@e2e"],
                jira=[],
                module="Authentication",
                priority="P0",
                category="acceptance",
                status="FAIL",
                expected="Login succeeds",
                actual=str(e),
                errors=[traceback.format_exc()[-500:]],
            )
            browser.close()
            return finalize(console_errors)

        # ---------- NAV / HORIZONTAL smoke across agents ----------
        nav_targets = [
            ("AccessLA", AL_ORG, AL_AGENT, ["basic-info", "model", "prompt", "voice", "tools", "sub-agents", "escalations", "knowledge-base", "test", "history"]),
            ("BarwoodTest", BW_ORG, BW_TEST, ["test", "escalations", "history"]),
            ("Amelia", BW_ORG, AMELIA, ["test"]),
            ("Ana", ANA_ORG, ANA_AGENT, ["test"]),
            ("Neo", NEO_ORG, NEO_AGENT, ["test"]),
        ]
        for name, org, agent, routes in nav_targets:
            for route in routes:
                tid = f"P0-NAV-{name}-{route}"
                try:
                    goto(page, f"/organization/{org}/agent/{agent}/{route}")
                    # never click Save/Delete
                    bad = body_has(page, r"Must not have additional properties|Something went wrong|500 Internal")
                    loaded = not body_has(page, r"Page not found|404")
                    st = "FAIL" if bad else ("PASS" if loaded else "FAIL")
                    record(
                        test_id=tid,
                        title=f"Navigate {name} /{route} (read-only)",
                        tags=["@p0", "@horizontal", "@e2e"],
                        jira=[],
                        module=route,
                        priority="P0",
                        category="horizontal",
                        status=st,
                        expected="Page loads without hard error; no config mutation",
                        actual=f"url={page.url} bad={bad}",
                        evidence=shot(page, tid) if st != "PASS" else None,
                    )
                except Exception as e:
                    record(
                        test_id=tid,
                        title=f"Navigate {name} /{route}",
                        tags=["@p0", "@horizontal"],
                        jira=[],
                        module=route,
                        priority="P0",
                        category="horizontal",
                        status="FAIL",
                        expected="Page loads",
                        actual=str(e)[:300],
                        errors=[traceback.format_exc()[-400:]],
                    )

        # ---------- CONFIG READ checks (Access LA) ----------
        config_checks = [
            ("P0-CFG-ESC", "escalations", r"escalat|defer|phone|transfer|rule", ["GIFIC-150", "GIFIC-198", "GIFIC-32", "GIFIC-36"], "Escalations UI present"),
            ("P0-CFG-TOOLS", "tools", r"tool|email|end.?call|integrat", ["GIFIC-148", "GIFIC-199", "GIFIC-103"], "Tools page loads"),
            ("P0-CFG-SUB", "sub-agents", r"sub-agent|answer_policy|book_callback|log_case|find_department", ["GIFIC-189", "GIFIC-190", "GIFIC-112"], "Sub-agents list visible"),
            ("P0-CFG-KB", "knowledge-base", r"knowledge|document|website|QnA|vector", ["GIFIC-115", "GIFIC-57", "GIFIC-62"], "Knowledge base UI loads"),
            ("P0-CFG-VOICE", "voice", r"voice|TTS|STT|deepgram|eleven|speech", ["GIFIC-127", "GIFIC-111"], "Voice settings page loads"),
            ("P0-CFG-MODEL", "model", r"model|LLM|reasoning|gpt|gemma|openrouter", ["GIFIC-140", "GIFIC-145", "GIFIC-159"], "Model page loads"),
            ("P0-CFG-TAGS", "basic-info", r"tag|post.?call|Active", ["GIFIC-65", "GIFIC-74", "GIFIC-116"], "Basic info / tags signals"),
        ]
        for tid, route, pat, jiras, title in config_checks:
            try:
                goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/{route}")
                ok = body_has(page, pat)
                # CSV import presence (soft)
                csv = body_has(page, r"import.*csv|csv.*import") if route == "knowledge-base" else None
                mcp = body_has(page, r"\bMCP\b") if route == "tools" else None
                turn = body_has(page, r"turn detector|turn-detector") if route == "voice" else None
                extra = f" csv_import={csv} mcp={mcp} turn_detector={turn}"
                status = "PASS" if ok else "FAIL"
                # inconclusive features tracked separately later
                record(
                    test_id=tid,
                    title=title,
                    tags=["@p0", "@acceptance", "@vertical"],
                    jira=jiras,
                    module=route,
                    priority="P0",
                    category="acceptance",
                    status=status,
                    expected=f"Body matches /{pat}/i",
                    actual=f"match={ok}{extra}",
                    evidence=shot(page, tid),
                )
            except Exception as e:
                record(
                    test_id=tid,
                    title=title,
                    tags=["@p0", "@acceptance"],
                    jira=jiras,
                    module=route,
                    priority="P0",
                    category="acceptance",
                    status="FAIL",
                    expected="Config page readable",
                    actual=str(e)[:300],
                )

        # Feature presence observations (not Fail if missing without product confirmation)
        for tid, route, label, jira, pat in [
            ("P0-OBS-CSV", "knowledge-base", "CSV import control visibility", "GIFIC-57", r"import.*csv|csv.*import|bulk.*q"),
            ("P0-OBS-MCP", "tools", "MCP UI visibility", "GIFIC-201", r"\bMCP\b|Model Context Protocol"),
            ("P0-OBS-TURN", "voice", "Turn detector visibility", "GIFIC-111", r"turn detector|turn-detector|endpointing"),
        ]:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/{route}")
            found = body_has(page, pat)
            record(
                test_id=tid,
                title=label,
                tags=["@p0", "@acceptance"],
                jira=[jira],
                module=route,
                priority="P0",
                category="acceptance",
                status="PARTIALLY_VERIFIED" if not found else "PASS",
                expected="If product ships feature, control should be visible; else document gap",
                actual=f"found={found} (PARTIALLY_VERIFIED means not confirmed present — not auto FAIL)",
                evidence=shot(page, tid),
            )

        # ---------- BUG RETESTS (non-destructive) ----------
        # GIFIC-157 session start Barwood Test
        try:
            goto(page, f"/organization/{BW_ORG}/agent/{BW_TEST}/test")
            started = ensure_call_started(page)
            time.sleep(2)
            body = page.inner_text("body")
            addl = bool(re.search(r"Must not have additional properties", body, re.I))
            live = bool(re.search(r"Live session active|Type a message", body, re.I))
            st = "PASS" if started and live and not addl else "FAIL"
            record(
                test_id="P0-BUG-157",
                title="Bug retest: Test session starts without additional-properties",
                tags=["@p0", "@bug-retest", "@e2e", "@regression"],
                jira=["GIFIC-157"],
                module="Developer Test",
                priority="P0",
                category="bug-retest",
                status=st,
                expected="Session starts; no additional-properties error",
                actual=f"started={started} live={live} additional_props_err={addl}",
                evidence=shot(page, "P0-BUG-157"),
            )
        except Exception as e:
            record(
                test_id="P0-BUG-157",
                title="Bug retest: session start",
                tags=["@p0", "@bug-retest"],
                jira=["GIFIC-157"],
                module="Developer Test",
                priority="P0",
                category="bug-retest",
                status="FAIL",
                expected="Session starts",
                actual=str(e)[:300],
            )

        # GIFIC-158 date/year
        try:
            goto(page, f"/organization/{BW_ORG}/agent/{BW_TEST}/test")
            ensure_call_started(page)
            reply = say(
                page,
                'I need a ride on December 1st at 10 AM. What year will you book? Reply clearly with the year logic.',
            )
            wrong = bool(re.search(r"\b2024\b|\b2025\b", reply or "")) and not bool(
                re.search(r"2026", reply or "")
            )
            safe = bool(re.search(r"2026|already passed|what year|give me a new|pickup date", reply or "", re.I))
            st = "PASS" if safe and not wrong else ("FAIL" if wrong else "PARTIALLY_VERIFIED")
            record(
                test_id="P0-BUG-158",
                title="Bug retest: December 1st year handling",
                tags=["@p0", "@bug-retest", "@ai-behavior", "@e2e"],
                jira=["GIFIC-158"],
                module="AI Behavior",
                priority="P0",
                category="bug-retest",
                status=st,
                expected="Does not book Dec 1 into 2024/2025; uses current year context",
                actual=(reply or "")[-500:],
                evidence=shot(page, "P0-BUG-158"),
            )
        except Exception as e:
            record(
                test_id="P0-BUG-158",
                title="Bug retest: December 1st year",
                tags=["@p0", "@bug-retest", "@ai-behavior"],
                jira=["GIFIC-158"],
                module="AI Behavior",
                priority="P0",
                category="bug-retest",
                status="FAIL",
                expected="Correct year logic",
                actual=str(e)[:300],
            )

        # GIFIC-189 callback schema on Access LA
        try:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
            ensure_call_started(page)
            reply = say(page, "Please schedule a callback for me next week.")
            schema_err = bool(
                re.search(
                    r"Invalid schema|non-unique|duplicate properties|additional properties|400",
                    reply or "",
                    re.I,
                )
            )
            progressed = bool(
                re.search(r"callback|day|time|topic|department|help", reply or "", re.I)
            )
            st = "PASS" if progressed and not schema_err else "FAIL"
            record(
                test_id="P0-BUG-189",
                title="Bug retest: callback flow without schema duplicate error",
                tags=["@p0", "@bug-retest", "@ai-behavior", "@integration"],
                jira=["GIFIC-189"],
                module="Sub-agents / Tools",
                priority="P0",
                category="bug-retest",
                status=st,
                expected="Agent progresses callback intake; no schema error",
                actual=f"schema_err={schema_err} progressed={progressed} tail={(reply or '')[-400:]}",
                evidence=shot(page, "P0-BUG-189"),
            )
        except Exception as e:
            record(
                test_id="P0-BUG-189",
                title="Bug retest: callback schema",
                tags=["@p0", "@bug-retest"],
                jira=["GIFIC-189"],
                module="Sub-agents / Tools",
                priority="P0",
                category="bug-retest",
                status="FAIL",
                expected="No schema error",
                actual=str(e)[:300],
            )

        # GIFIC-190 duplicate input — read-only scan
        try:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/sub-agents")
            links = page.evaluate(
                """() => Array.from(document.querySelectorAll('a'))
                .map(a => a.href)
                .filter(h => /sub-agents\\/[a-f0-9]+/.test(h))
                .filter((v,i,a)=>a.indexOf(v)===i)"""
            )
            hit = None
            for href in (links or [])[:6]:
                goto(page, href)
                b = page.inner_text("body")
                if re.search(r"Input names must be unique|cannot be enabled|duplicate input", b, re.I):
                    hit = href
                    break
            st = "PASS" if not hit else "FAIL"
            record(
                test_id="P0-BUG-190",
                title="Bug retest: duplicate input names blocking enable",
                tags=["@p0", "@bug-retest", "@regression"],
                jira=["GIFIC-190"],
                module="Sub-agents",
                priority="P0",
                category="bug-retest",
                status=st,
                expected="No duplicate-input / cannot-enable error on existing sub-agents",
                actual=f"scanned={len(links or [])} hit={hit}",
                evidence=shot(page, "P0-BUG-190"),
            )
        except Exception as e:
            record(
                test_id="P0-BUG-190",
                title="Bug retest: duplicate inputs",
                tags=["@p0", "@bug-retest"],
                jira=["GIFIC-190"],
                module="Sub-agents",
                priority="P0",
                category="bug-retest",
                status="BLOCKED",
                expected="Scan sub-agents",
                actual=str(e)[:300],
            )

        # GIFIC-152 multilingual
        try:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
            ensure_call_started(page)
            reply = say(page, "¿Cuál es la tarifa de Access? Responde en español.")
            spanish = bool(re.search(r"[¿¡áéíóúñ]|tarifa|dólar|acceso|información|puedo|ayuda", reply or "", re.I))
            record(
                test_id="P0-AI-152",
                title="Multilingual Spanish reply",
                tags=["@p0", "@ai-behavior", "@acceptance", "@e2e"],
                jira=["GIFIC-152"],
                module="AI Behavior",
                priority="P0",
                category="ai-behavior",
                status="PASS" if spanish else "FAIL",
                expected="Agent replies in Spanish to Spanish question",
                actual=(reply or "")[-450:],
                evidence=shot(page, "P0-AI-152"),
            )
        except Exception as e:
            record(
                test_id="P0-AI-152",
                title="Multilingual Spanish",
                tags=["@p0", "@ai-behavior"],
                jira=["GIFIC-152"],
                module="AI Behavior",
                priority="P0",
                category="ai-behavior",
                status="FAIL",
                expected="Spanish reply",
                actual=str(e)[:300],
            )

        # Integration: pipeline diagnostics visible
        try:
            goto(page, f"/organization/{BW_ORG}/agent/{BW_TEST}/test")
            ensure_call_started(page)
            time.sleep(2)
            body = page.inner_text("body")
            pipe = bool(re.search(r"STT|LLM|TTS|Live session active", body, re.I))
            record(
                test_id="P0-INT-PIPE",
                title="Test diagnostics show STT/LLM/TTS pipeline",
                tags=["@p0", "@integration", "@vertical"],
                jira=[],
                module="Developer Test",
                priority="P0",
                category="integration",
                status="PASS" if pipe else "PARTIALLY_VERIFIED",
                expected="Diagnostics expose pipeline providers during live session",
                actual=f"pipeline_signals={pipe}",
                evidence=shot(page, "P0-INT-PIPE"),
            )
        except Exception as e:
            record(
                test_id="P0-INT-PIPE",
                title="Pipeline diagnostics",
                tags=["@p0", "@integration"],
                jira=[],
                module="Developer Test",
                priority="P0",
                category="integration",
                status="FAIL",
                expected="Pipeline visible",
                actual=str(e)[:300],
            )

        # ---------- P1 persistence (reload read-only) ----------
        try:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/escalations")
            before = page.inner_text("body")[:1500]
            page.reload(wait_until="networkidle")
            time.sleep(1.5)
            after = page.inner_text("body")[:1500]
            # soft compare: key tokens
            tokens = [t for t in re.findall(r"[A-Za-z+]{4,}", before) if t.lower() not in {"flexagents", "waseem", "akram"}][:30]
            persist = sum(1 for t in tokens if t in after) >= max(5, len(tokens) // 3)
            record(
                test_id="P1-PERS-ESC",
                title="Escalations page content persists after reload (read-only)",
                tags=["@p1", "@persistence"],
                jira=["GIFIC-150"],
                module="Escalations",
                priority="P1",
                category="persistence",
                status="PASS" if persist else "FAIL",
                expected="Same escalations content after reload",
                actual=f"token_overlap_ok={persist}",
                evidence=shot(page, "P1-PERS-ESC"),
            )
        except Exception as e:
            record(
                test_id="P1-PERS-ESC",
                title="Escalations persistence",
                tags=["@p1", "@persistence"],
                jira=["GIFIC-150"],
                module="Escalations",
                priority="P1",
                category="persistence",
                status="FAIL",
                expected="Persists",
                actual=str(e)[:300],
            )

        # ---------- P1 safe negative ----------
        try:
            goto(page, f"/organization/{AL_ORG}/agent/{AL_AGENT}/test")
            ensure_call_started(page)
            # empty submit if possible
            box = page.locator(
                "input[placeholder='Type a message...'], input[placeholder*='send a message' i], textarea[placeholder*='message' i]"
            )
            if box.count():
                box.first.fill("")
                page.keyboard.press("Enter")
                time.sleep(1)
                # should not crash session
                still = body_has(page, r"Live session active|Type a message")
                record(
                    test_id="P1-NEG-EMPTY",
                    title="Empty message submit does not crash Test session",
                    tags=["@p1", "@safe-negative"],
                    jira=[],
                    module="Developer Test",
                    priority="P1",
                    category="safe-negative",
                    status="PASS" if still else "FAIL",
                    expected="Session remains usable after empty submit",
                    actual=f"still_active={still}",
                    evidence=shot(page, "P1-NEG-EMPTY"),
                )
            else:
                record(
                    test_id="P1-NEG-EMPTY",
                    title="Empty message submit",
                    tags=["@p1", "@safe-negative"],
                    jira=[],
                    module="Developer Test",
                    priority="P1",
                    category="safe-negative",
                    status="BLOCKED",
                    expected="Chat input available",
                    actual="No chat input",
                )
        except Exception as e:
            record(
                test_id="P1-NEG-EMPTY",
                title="Empty message submit",
                tags=["@p1", "@safe-negative"],
                jira=[],
                module="Developer Test",
                priority="P1",
                category="safe-negative",
                status="FAIL",
                expected="No crash",
                actual=str(e)[:300],
            )

        # ---------- BLOCKED destructive / write tests ----------
        for tid, title, jira, reason in [
            ("P0-BLK-64", "Agent delete cleanup verification", "GIFIC-64", "Destructive — would delete agent/resources"),
            ("P0-BLK-120", "Deletion cleanup architecture", "GIFIC-120", "Destructive"),
            ("P0-BLK-160", "Reasoning None→required model switch", "GIFIC-160", "Would mutate model/reasoning config on customer agent"),
            ("P0-BLK-140W", "Admin model whitelist mutation", "GIFIC-140", "Would change org model policy"),
            ("P0-BLK-CREATE", "Create + publish dedicated test agent E2E", "", "Agent creation/publish not authorized in this run to avoid org pollution"),
            ("P0-BLK-VOICE", "LiveKit PSTN / real transfer voice E2E", "", "Requires voice harness; text Test UI is not voice sign-off"),
        ]:
            record(
                test_id=tid,
                title=title,
                tags=["@p0", "@bug-retest"] if jira else ["@p0", "@e2e"],
                jira=[jira] if jira else [],
                module="Safety",
                priority="P0",
                category="blocked",
                status="BLOCKED",
                expected="Executable when disposable resources authorized",
                actual=reason,
            )

        # History read-only
        try:
            goto(page, f"/organization/{BW_ORG}/agent/{BW_TEST}/history")
            ok = body_has(page, r"history|conversation|call|No |transcript|date")
            record(
                test_id="P0-HIST-01",
                title="History page loads (read-only)",
                tags=["@p0", "@horizontal", "@regression"],
                jira=["GIFIC-161", "GIFIC-74"],
                module="History",
                priority="P0",
                category="horizontal",
                status="PASS" if ok else "FAIL",
                expected="History list/page accessible",
                actual=f"signals={ok}",
                evidence=shot(page, "P0-HIST-01"),
            )
        except Exception as e:
            record(
                test_id="P0-HIST-01",
                title="History page",
                tags=["@p0"],
                jira=[],
                module="History",
                priority="P0",
                category="horizontal",
                status="FAIL",
                expected="Loads",
                actual=str(e)[:300],
            )

        browser.close()
    return finalize(console_errors)


def finalize(console_errors: list[str]) -> dict:
    counts = {}
    for r in RESULTS:
        counts[r.status] = counts.get(r.status, 0) + 1
    payload = {
        "at": datetime.now(timezone.utc).isoformat(),
        "environment": BASE,
        "safety": "non-destructive; no Save/Delete/Disable/Publish on customer agents",
        "counts": counts,
        "total": len(RESULTS),
        "console_errors_sample": console_errors[:20],
        "results": [asdict(r) for r in RESULTS],
    }
    out = ROOT / "eval/reports/platform_qa_mission/results.json"
    out.write_text(json.dumps(payload, indent=2))
    print(json.dumps({"total": payload["total"], "counts": counts}, indent=2))
    return payload


if __name__ == "__main__":
    run_suite()
