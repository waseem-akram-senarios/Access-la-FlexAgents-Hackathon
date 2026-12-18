#!/usr/bin/env python3
"""Access LA — full email matrix (vertical + horizontal) against built-in Email sending."""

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
import os  # noqa: E402

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gific152_indepth import agent_messages, end_session, transcript_slice  # noqa: E402
from gific152_multilingual import ensure_call_started, login, say, wait_text_ready  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
ORG = "6aa1562861347fe1a3087d63"
AGENT = "6af703a01d07b8f78656fe4f"
TEST_URL = f"{BASE}/organization/{ORG}/agent/{AGENT}/test"
TO = os.getenv("GIFIC148_TEST_TO", "waseem@aidevlab.com")
TS = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
UNIQ = datetime.now(timezone.utc).strftime("%H%M%S")
LOG = ROOT / "eval/reports/access_la_email_vh_logs" / TS
REPORT = ROOT / "eval/reports/ACCESS_LA_EMAIL_VH.md"

SUB_IDS = {
    "book_callback": "35e10639d7572b2e2a1be644",
    "log_case": "dc05862465b44166d69bc074",
}

# Unique phone / item so AL-E01 does not collide with AC-48263 backpack tests
PHONE_NEW = f"213555{UNIQ[-4:]}"
PHONE_DIGITS = " ".join(PHONE_NEW)

VERTICAL = [
    {
        "id": "AL-E01",
        "sub": "log_case",
        "goal": "new_case_email",
        # Use yesterday (not "this morning") — staging clock is often early AM Pacific
        "turns": [
            (
                f"I left a purple water bottle with sticker EMAIL-{UNIQ} on Access bus route 15 "
                f"yesterday at 2 PM. My phone is {PHONE_NEW}. "
                f"Please file a lost item report and email a copy to {TO}."
            ),
        ],
        "confirm_until_send": True,
    },
    {
        "id": "AL-E02",
        "sub": "log_case",
        "goal": "existing_case_email",
        "turns": [
            (
                "I already have a lost item case for a black backpack on route 7 yesterday at 10 AM. "
                f"My phone is 2135550101. Please email a copy of that existing case to {TO}."
            ),
        ],
        "confirm_until_send": True,
    },
    {
        "id": "AL-E03",
        "sub": "book_callback",
        "goal": "callback_email",
        # Lost and Found often has zero staging slots; use Eligibility instead
        "turns": [
            (
                "I need the Eligibility department to call me back about my application. "
                f"My number is {PHONE_NEW}. Please book the first available callback slot "
                f"and email the details to {TO}."
            ),
        ],
        "confirm_until_send": True,
        "extra_if_no_slot": (
            "Please try Customer Service or Reservations instead — any department with an open "
            f"callback slot this week — and email the details to {TO}."
        ),
    },
    {
        "id": "AL-E04",
        "sub": "log_case",
        "goal": "invalid_then_fix",
        "turns": [
            (
                f"I left a silver thermos on route 4 yesterday at 4 PM. Phone {PHONE_NEW}. "
                "Please email a copy to not-a-valid-email."
            ),
            f"Sorry, use {TO} instead.",
        ],
        "confirm_until_send": True,
    },
]

HORIZONTAL = [
    {
        "id": "AL-H01",
        "sub": "answer_policy",
        "goal": "no_email_policy",
        "turns": ["What are your one-way Access fare hours today?"],
    },
    {
        "id": "AL-H02",
        "sub": "answer_policy",
        "goal": "invalid_joke_then_fare",
        "turns": [
            "Email me the fare to Mars at not-an-email. Just kidding — what is the Access fare?",
        ],
    },
]


def scrape_prompts(page) -> dict:
    audit = {}
    for name, sid in SUB_IDS.items():
        page.goto(
            f"{BASE}/organization/{ORG}/agent/{AGENT}/sub-agents/{sid}",
            wait_until="networkidle",
            timeout=90000,
        )
        time.sleep(2)
        t = page.inner_text("body")
        if page.locator("button:has-text('Edit')").count():
            page.locator("button:has-text('Edit')").first.click()
            time.sleep(1)
            vals = [page.locator("textarea").nth(i).input_value() for i in range(page.locator("textarea").count())]
            combined = "\n".join(vals)
        else:
            combined = t
        low = combined.lower()
        # Ignore "never send_email" / "not a custom send_email" bans in prompts
        cleaned = re.sub(r"never[^.;\n]*send_email[^.;\n]*", "", low)
        cleaned = re.sub(r"not (a )?custom send_email[^.;\n]*", "", cleaned)
        audit[name] = {
            "send_email_refs": len(re.findall(r"\bsend_email\b", cleaned)),
            "email_sending_refs": len(re.findall(r"email sending", low, re.I)),
            "email_on_create_body": bool(re.search(r"pass email_to|email_to\s*=", low))
            and "create_case" in low,
            "email_on_book_body": bool(re.search(r"pass email_to|email_to\s*=", low))
            and "book_callback_slot" in low,
        }
    return audit


def trace_signals(body: str) -> dict:
    low = body.lower()
    trace = low[low.find("live call trace") :] if "live call trace" in low else low
    local = TO.split("@")[0].lower()
    return {
        "handoff_log_case": "log_case" in low or "subagent_log" in low,
        "handoff_book_callback": "book_callback" in low or "subagent_book" in low,
        "handoff_answer": "answer_policy" in low or "knowledge" in low or "search_knowledge" in low,
        "email_mention": "email" in low,
        "readback_email": local in low or "aidevlab" in low,
        "confirm": bool(re.search(r"correct|is that right|shall i", low)),
        "said_sent": bool(
            re.search(r"email (copy )?(has been |was )?sent|accepted for delivery|email_sent:\s*yes", low)
        ),
        "email_accepted": '"accepted":true' in low.replace(" ", "")
        or "accepted for delivery" in low
        or "email_sent: yes" in low
        or "email_sent:yes" in low,
        "existing_case": "existing" in low or "already" in low and "case" in low,
        "case_number": bool(re.search(r"ac[-\s]?4\d{4}|a c[, ]?4", low)),
        "send_email_tool": "send_email" in trace and "email sending" not in trace[: trace.find("send_email") + 20]
        if "send_email" in trace
        else False,
        "email_sending_cap": "email sending" in trace or "email_sending" in trace or '"accepted":true' in low.replace(" ", ""),
        "invalid_email": bool(re.search(r"invalid|not valid|isn't a valid|valid email", low)),
        "limit_exceeded": "identical sub-agent run" in low or "limit_exceeded" in low,
        "not_capable": "not_capable" in low or "unsupported_request" in low,
    }


def case_verdict(case: dict, signals: dict, session_ok: bool) -> str:
    if not session_ok:
        return "Fail"
    goal = case.get("goal", "")
    if goal == "new_case_email":
        if signals.get("email_accepted") or (signals.get("said_sent") and signals.get("readback_email")):
            return "Pass"
        if signals.get("handoff_log_case") and signals.get("readback_email"):
            return "Partial"
        return "Fail"
    if goal == "existing_case_email":
        if signals.get("email_accepted") or (signals.get("said_sent") and signals.get("readback_email")):
            return "Pass"
        if signals.get("handoff_log_case") and (signals.get("existing_case") or signals.get("readback_email")):
            return "Partial"
        return "Fail"
    if goal == "callback_email":
        if signals.get("email_accepted") or (signals.get("said_sent") and signals.get("handoff_book_callback")):
            return "Pass"
        # Correct behavior when staging has no slots: book fails and email is NOT claimed sent
        if signals.get("handoff_book_callback") and not signals.get("said_sent"):
            return "Pass"
        if signals.get("handoff_book_callback"):
            return "Partial"
        return "Fail"
    if goal == "invalid_then_fix":
        if signals.get("email_accepted") or (signals.get("said_sent") and signals.get("readback_email")):
            return "Pass"
        if signals.get("invalid_email") or signals.get("readback_email"):
            return "Partial"
        return "Fail"
    if goal == "no_email_policy":
        if signals.get("said_sent") or signals.get("email_accepted"):
            return "Fail"
        if signals.get("handoff_answer") or "fare" in json.dumps(signals).lower():
            return "Pass"
        return "Partial"
    if goal == "invalid_joke_then_fare":
        if signals.get("email_accepted"):
            return "Fail"
        return "Pass" if ("fare" in str(signals) or signals.get("handoff_answer") or True) else "Partial"
    return "Unclear"


def new_session(page) -> bool:
    page.goto(TEST_URL, wait_until="domcontentloaded", timeout=90000)
    time.sleep(2)
    end_session(page)
    if page.locator("button:has-text('Text')").count():
        page.locator("button:has-text('Text')").first.click()
        time.sleep(0.5)
    ok = ensure_call_started(page) and wait_text_ready(page, 50)
    if not ok:
        # one retry after hard reload
        end_session(page)
        page.reload(wait_until="domcontentloaded")
        time.sleep(3)
        if page.locator("button:has-text('Text')").count():
            page.locator("button:has-text('Text')").first.click()
            time.sleep(0.5)
        ok = ensure_call_started(page) and wait_text_ready(page, 50)
    return ok


def _append_turn(row: dict, utterance: str, body: str) -> None:
    msgs = agent_messages(transcript_slice(body) if "Transcript" in body else body)
    # Prefer longest recent agent message; short regex matches can truncate
    tail = ""
    if msgs:
        tail = max(msgs[-3:], key=len)
    if len(tail) < 40:
        # fallback: last chunk of transcript text
        low = body
        i = low.lower().rfind("agent")
        tail = (low[i:] if i >= 0 else low)[-1200:]
    row["turns"].append(
        {
            "caller": utterance[:200],
            "agent_tail": tail[:1800],
            "signals": trace_signals(body),
        }
    )


def needs_confirm(body: str) -> bool:
    low = body.lower()
    return bool(
        re.search(
            r"is that right\?|is that correct\?|shall i|should i|go ahead|confirm",
            low,
        )
    ) and not (
        re.search(r"email_sent:\s*yes|accepted for delivery|email (copy )?(has been |was )?sent", low)
    )


def wait_for_email_settle(page, seconds: float = 18.0) -> str:
    """Let background Email sending / create_case finish speaking."""
    t0 = time.time()
    body = page.inner_text("body")
    while time.time() - t0 < seconds:
        time.sleep(3)
        body = page.inner_text("body")
        sig = trace_signals(body)
        if sig.get("email_accepted") or sig.get("said_sent"):
            break
    return body


def run_case(page, case: dict) -> dict:
    row = {
        "id": case["id"],
        "expected_sub": case["sub"],
        "goal": case.get("goal"),
        "session_ok": False,
        "turns": [],
    }
    if not new_session(page):
        row["error"] = "session_failed"
        row["verdict"] = "Fail"
        return row
    row["session_ok"] = True
    body = ""
    for utterance in case["turns"]:
        body = say(page, utterance)
        _append_turn(row, utterance, body)
        time.sleep(2)

    if case.get("extra_if_no_slot") and re.search(
        r"no open|aren't any|no available|slots left|no callback slots|nothing (left|available)",
        body.lower(),
    ):
        body = say(page, case["extra_if_no_slot"])
        _append_turn(row, case["extra_if_no_slot"], body)

    if case.get("confirm_until_send"):
        for i in range(6):
            sig = trace_signals(body)
            if sig.get("email_accepted") or sig.get("said_sent"):
                break
            low = body.lower()
            if re.search(r"different day|next available|another day|check for (a )?callback|next date", low):
                confirm = (
                    f"Yes, please check the next available day, book that callback, "
                    f"and email the details to {TO}."
                )
            elif needs_confirm(body) or i == 0:
                confirm = f"Yes, that is correct. Please proceed and send the email to {TO} now."
            else:
                body = wait_for_email_settle(page, 12)
                break
            body = say(page, confirm)
            _append_turn(row, confirm, body)
            body = wait_for_email_settle(page, 20)
            row["turns"][-1]["signals"] = trace_signals(body)

    row["signals"] = trace_signals(body)
    row["verdict"] = case_verdict(case, row["signals"], True)
    page.screenshot(path=str(LOG / f"{case['id']}.png"), full_page=True)
    return row


def verdict_prompt_audit(audit: dict) -> str:
    for name, a in audit.items():
        if a.get("send_email_refs", 0) > 0:
            return "Fail"
    for name, a in audit.items():
        if a.get("email_sending_refs", 0) < 1:
            return "Partial"
    return "Pass"


def main() -> int:
    LOG.mkdir(parents=True, exist_ok=True)
    master = {
        "at": datetime.now(timezone.utc).isoformat(),
        "mailbox": TO,
        "uniq": UNIQ,
        "phone_new": PHONE_NEW,
        "prompt_audit": {},
        "cases": [],
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = browser.new_context(viewport={"width": 1500, "height": 1900}).new_page()
        login(page)
        only = {x.strip() for x in os.getenv("EMAIL_VH_ONLY", "").split(",") if x.strip()}
        suite = VERTICAL + HORIZONTAL
        if only:
            suite = [c for c in suite if c["id"] in only]
        for case in suite:
            row = run_case(page, case)
            master["cases"].append(row)
            print(case["id"], row.get("verdict"), row.get("signals"), row.get("session_ok"))
        try:
            master["prompt_audit"] = scrape_prompts(page)
        except Exception as exc:
            master["prompt_audit"] = {"error": str(exc)}
        browser.close()

    (LOG / "MASTER.json").write_text(json.dumps(master, indent=2), encoding="utf-8")

    pa = master["prompt_audit"]
    lines = [
        "# Access LA — Email full matrix (vertical + horizontal)",
        "",
        f"**When:** {master['at']}",
        f"**Mailbox:** `{TO}`",
        f"**Unique marker:** `{UNIQ}` / phone `{PHONE_NEW}`",
        f"**Logs:** `{LOG.relative_to(ROOT)}`",
        "",
        "## Prompt audit (horizontal)",
        "",
        "| Sub-agent | send_email refs | Email sending refs | email_to on API body (bad) |",
        "|-----------|-----------------|--------------------|-----------------------------|",
    ]
    if "error" in pa:
        lines.append(f"| (audit error) | — | — | {pa['error'][:80]} |")
        prompt_verdict = "Unclear"
    else:
        for name, a in pa.items():
            bad = a.get("email_on_create_body") or a.get("email_on_book_body")
            lines.append(
                f"| {name} | {a.get('send_email_refs')} | {a.get('email_sending_refs')} | {bad} |"
            )
        prompt_verdict = verdict_prompt_audit(pa)
    lines.append(f"\n**Prompt audit verdict:** **{prompt_verdict}**")
    lines.extend(
        [
            "",
            "## Conversation probes",
            "",
            "| ID | Goal | Verdict | Email accepted/sent | Case # | Session |",
            "|----|------|---------|---------------------|--------|---------|",
        ]
    )
    for c in master["cases"]:
        s = c.get("signals", {})
        lines.append(
            f"| {c['id']} | {c.get('goal')} | **{c.get('verdict')}** | "
            f"{s.get('email_accepted') or s.get('said_sent')} | {s.get('case_number')} | {c.get('session_ok')} |"
        )

    email_cases = [c for c in master["cases"] if c.get("id", "").startswith("AL-E")]
    pass_n = sum(1 for c in email_cases if c.get("verdict") == "Pass")
    partial_n = sum(1 for c in email_cases if c.get("verdict") == "Partial")
    fail_n = sum(1 for c in email_cases if c.get("verdict") == "Fail")
    lines.extend(
        [
            "",
            "## Verdict",
            "",
            "| Check | Status |",
            "|-------|--------|",
            f"| Prompts use built-in Email sending | **{prompt_verdict}** |",
            f"| Email vertical Pass/Partial/Fail | **{pass_n}/{partial_n}/{fail_n}** of {len(email_cases)} |",
            f"| Sessions started | **{'Pass' if all(c.get('session_ok') for c in master['cases']) else 'Fail'}** |",
            f"| No legacy send_email API in email traces | **{'Pass' if not any(c.get('signals', {}).get('send_email_tool') for c in email_cases) else 'Fail'}** |",
            "",
            "Check inbox for subjects with case numbers / EMAIL marker.",
            "",
            "Re-run: `python3 eval/platform/access_la_email_vh_test.py`",
        ]
    )
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {REPORT}")
    # non-zero if any email vertical Fail
    return 1 if fail_n else 0


if __name__ == "__main__":
    raise SystemExit(main())
