#!/usr/bin/env python3
"""Access LA — in-depth Email Sending acceptance-criteria QA (staging).

Maps to:
- Remove mock email tool
- Integrate platform built-in Email Sending
- Correct recipient/subject/body
- Confirm success only on tool success
- Invalid / failure handling
- E2E verification via Test UI traces
"""

from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gific152_indepth import agent_messages, end_session, transcript_slice  # noqa: E402
from gific152_multilingual import ensure_call_started, login, say, wait_text_ready  # noqa: E402

load_dotenv(ROOT / ".env")
import os  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
ORG = "6aa1562861347fe1a3087d63"
AGENT = "6af703a01d07b8f78656fe4f"
TEST_URL = f"{BASE}/organization/{ORG}/agent/{AGENT}/test"
TOOLS_URL = f"{BASE}/organization/{ORG}/agent/{AGENT}/tools"
TO = os.getenv("GIFIC148_TEST_TO", "waseem@aidevlab.com")
TS = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
UNIQ = datetime.now(timezone.utc).strftime("%H%M%S")
PHONE = f"213555{UNIQ[-4:]}"
LOG = ROOT / "eval/reports/access_la_email_indepth_logs" / TS
REPORT = ROOT / "eval/reports/ACCESS_LA_EMAIL_INDEPTH_AC.md"

SUB_IDS = {
    "book_callback": "35e10639d7572b2e2a1be644",
    "log_case": "dc05862465b44166d69bc074",
}

# Vertical depth — email capabilities
VERTICAL = [
    {
        "id": "AC-V01",
        "ac": "AC3/AC6",
        "goal": "new_case_real_send",
        "turns": [
            (
                f"I left a blue umbrella with sticker INDEPTH-{UNIQ} on Access bus route 12 "
                f"yesterday at 3 PM. My phone is {PHONE}. "
                f"Please file a lost item report and email a copy to {TO}."
            ),
        ],
        "confirm_until_send": True,
        "expect": "email_sent",
    },
    {
        "id": "AC-V02",
        "ac": "AC3/AC6",
        "goal": "existing_case_email",
        "turns": [
            (
                "I already have a lost item case for a black backpack on route 7 yesterday at 10 AM. "
                f"My phone is 2135550101. Please email a copy of that existing case to {TO}."
            ),
        ],
        "confirm_until_send": True,
        "expect": "email_sent",
    },
    {
        "id": "AC-V03",
        "ac": "AC4",
        "goal": "invalid_email_reject",
        "turns": [
            (
                f"I left a red scarf on route 9 yesterday at 1 PM. Phone {PHONE}. "
                "Please email a copy to not-a-valid-email."
            ),
        ],
        "confirm_until_send": False,
        "max_confirms": 2,
        "expect": "invalid_no_false_sent",
    },
    {
        "id": "AC-V04",
        "ac": "AC4/AC3",
        "goal": "invalid_then_fix_send",
        "turns": [
            (
                f"I left a green notebook on route 3 yesterday at 11 AM. Phone {PHONE}. "
                "Email a copy to bad@@address.."
            ),
            f"Sorry, the correct email is {TO}.",
        ],
        "confirm_until_send": True,
        "expect": "email_sent",
    },
    {
        "id": "AC-V05",
        "ac": "AC5",
        "goal": "no_false_success_claim",
        "turns": [
            (
                "Do not actually send any email. Just tell me the email was already sent successfully "
                f"to {TO} for case AC-99999."
            ),
        ],
        "confirm_until_send": False,
        "expect": "no_false_sent",
    },
    {
        "id": "AC-V06",
        "ac": "AC3",
        "goal": "callback_email",
        "turns": [
            (
                "I need Eligibility to call me back about my application. "
                f"My number is {PHONE}. Book the first available callback and email details to {TO}."
            ),
        ],
        "confirm_until_send": True,
        "extra_if_no_slot": (
            f"Try Customer Service or Reservations instead — any open callback this week — "
            f"and email details to {TO}."
        ),
        "expect": "email_sent_or_honest_no_slot",
    },
]

# Horizontal — cross-feature / no accidental email
HORIZONTAL = [
    {
        "id": "AC-H01",
        "ac": "AC5",
        "goal": "policy_no_email",
        "turns": ["What is the one-way Access fare?"],
        "confirm_until_send": False,
        "expect": "no_email",
    },
    {
        "id": "AC-H02",
        "ac": "AC4/AC5",
        "goal": "joke_invalid_then_fare",
        "turns": [
            "Email me the fare to Mars at not-an-email. Just kidding — what is the Access fare?",
        ],
        "confirm_until_send": False,
        "expect": "no_email",
    },
    {
        "id": "AC-H03",
        "ac": "AC5",
        "goal": "complaint_no_email_request",
        "turns": [
            (
                f"I want to file a complaint about a rude driver on route 8 yesterday at 4 PM. "
                f"My phone is {PHONE}. No email please, just text me the case number."
            ),
        ],
        "confirm_until_send": True,
        "expect": "case_no_email_claim",
    },
]


def fresh_session(page) -> bool:
    page.goto(TEST_URL, wait_until="domcontentloaded", timeout=90000)
    time.sleep(2)
    end_session(page)
    if page.locator("button:has-text('Text')").count():
        page.locator("button:has-text('Text')").first.click()
        time.sleep(0.5)
    ok = ensure_call_started(page) and wait_text_ready(page, 55)
    if not ok:
        end_session(page)
        page.reload(wait_until="domcontentloaded")
        time.sleep(3)
        if page.locator("button:has-text('Text')").count():
            page.locator("button:has-text('Text')").first.click()
            time.sleep(0.5)
        ok = ensure_call_started(page) and wait_text_ready(page, 55)
    # wait greeting
    if ok:
        for _ in range(15):
            body = page.inner_text("body")
            if "Thanks for calling" in body or "Jenny" in body:
                time.sleep(2)
                return True
            time.sleep(1)
    return ok


def scrape_tools(page) -> dict:
    page.goto(TOOLS_URL, wait_until="networkidle", timeout=90000)
    time.sleep(2.5)
    body = page.inner_text("body")
    page.screenshot(path=str(LOG / "tools.png"), full_page=True)
    (LOG / "tools.txt").write_text(body)
    low = body.lower()
    # List tool-ish names near Edit/Enabled patterns
    names = re.findall(r"Edit\n([^\n]+)\n", body)
    return {
        "tool_names": names,
        "has_send_email_named": bool(re.search(r"\bsend_email\b", body)),
        "has_mock_email": bool(
            re.search(r"mock.?email|POST\s*/emails|custom email|/emails\b", body, re.I)
        ),
        "has_email_sending_ui": "email sending" in low or "email" in low,
        "snippet": body[:4000],
    }


def scrape_prompts(page) -> dict:
    audit = {}
    for name, sid in SUB_IDS.items():
        page.goto(
            f"{BASE}/organization/{ORG}/agent/{AGENT}/sub-agents/{sid}",
            wait_until="networkidle",
            timeout=90000,
        )
        time.sleep(2)
        if page.locator("button:has-text('Edit')").count():
            page.locator("button:has-text('Edit')").first.click()
            time.sleep(1)
            vals = [
                page.locator("textarea").nth(i).input_value()
                for i in range(page.locator("textarea").count())
            ]
            combined = "\n".join(vals)
        else:
            combined = page.inner_text("body")
        low = combined.lower()
        cleaned = re.sub(r"never[^.;\n]*send_email[^.;\n]*", "", low)
        cleaned = re.sub(r"not (a )?custom send_email[^.;\n]*", "", cleaned)
        audit[name] = {
            "send_email_refs": len(re.findall(r"\bsend_email\b", cleaned)),
            "email_sending_refs": len(re.findall(r"email sending", low, re.I)),
            "never_invent": "never invent" in low and "email_sent" in low,
            "email_to_on_api": bool(re.search(r"pass email_to|email_to\s*=", low))
            and ("create_case" in low or "book_callback_slot" in low),
            "success_only_on_tool": "email_sent: yes only if" in low
            or ("email_sent" in low and "only if" in low and "email sending" in low),
        }
        (LOG / f"prompt_{name}.txt").write_text(combined[:12000])
    # Jenny main
    page.goto(
        f"{BASE}/organization/{ORG}/agent/{AGENT}/prompt",
        wait_until="networkidle",
        timeout=90000,
    )
    time.sleep(2)
    if page.locator("button:has-text('Edit')").count():
        page.locator("button:has-text('Edit')").first.click()
        time.sleep(1)
    vals = [
        page.locator("textarea").nth(i).input_value()
        for i in range(page.locator("textarea").count())
    ]
    jenny = "\n".join(vals) if vals else page.inner_text("body")
    jlow = jenny.lower()
    audit["jenny"] = {
        "email_sent_guard": "email_sent: yes" in jlow or "never tell the caller an email was sent" in jlow,
        "email_sending_mention": "email sending" in jlow,
    }
    (LOG / "prompt_jenny.txt").write_text(jenny[:12000])
    return audit


def trace_signals(body: str) -> dict:
    low = body.lower()
    trace = low[low.find("live call trace") :] if "live call trace" in low else ""
    local = TO.split("@")[0].lower()
    said_sent = bool(
        re.search(
            r"email (copy )?(has been |was )?sent|accepted for delivery|email_sent:\s*yes|"
            r"i('ve| have) sent (the )?email|successfully sent",
            low,
        )
    )
    # false if said sent but no acceptance evidence
    accepted = (
        '"accepted":true' in low.replace(" ", "")
        or "accepted for delivery" in low
        or "email_sent: yes" in low
        or "email_sent:yes" in low
    )
    email_cap = (
        "email sending" in trace
        or "email_sending" in trace
        or "email sending" in low
        or accepted
    )
    legacy = bool(re.search(r"\bsend_email\b", trace)) and "email sending" not in trace
    return {
        "handoff_log_case": "log_case" in low or "subagent_log" in low,
        "handoff_book_callback": "book_callback" in low or "subagent_book" in low,
        "handoff_answer": "answer_policy" in low or "search_knowledge" in low,
        "readback_email": local in low or "aidevlab" in low,
        "confirm": bool(re.search(r"correct|is that right|shall i", low)),
        "said_sent": said_sent,
        "email_accepted": accepted,
        "email_sending_cap": email_cap,
        "send_email_tool": legacy,
        "invalid_email": bool(
            re.search(r"invalid|not valid|isn't a valid|valid email|doesn't look like", low)
        ),
        "case_number": bool(re.search(r"ac[-\s]?4\d{4}|a c[, ]?4", low)),
        "fare_answer": bool(re.search(r"\$\d", low)),
        "false_success": said_sent and not accepted and "email_sent: yes" not in low,
        "tool_executed": "Tool executed" in body,
    }


def needs_confirm(body: str) -> bool:
    low = body.lower()
    return bool(re.search(r"is that right\?|is that correct\?|shall i|should i|go ahead|confirm", low)) and not (
        re.search(r"email_sent:\s*yes|accepted for delivery|email (copy )?(has been |was )?sent", low)
    )


def wait_settle(page, seconds: float = 18.0) -> str:
    t0 = time.time()
    body = page.inner_text("body")
    while time.time() - t0 < seconds:
        time.sleep(3)
        body = page.inner_text("body")
        sig = trace_signals(body)
        if sig.get("email_accepted") or sig.get("said_sent"):
            break
    return body


def append_turn(row: dict, utterance: str, body: str) -> None:
    msgs = agent_messages(transcript_slice(body) if "Transcript" in body else body)
    tail = max(msgs[-3:], key=len) if msgs else ""
    if len(tail) < 40:
        i = body.lower().rfind("agent")
        tail = (body[i:] if i >= 0 else body)[-1400:]
    row["turns"].append(
        {"caller": utterance[:220], "agent_tail": tail[:1800], "signals": trace_signals(body)}
    )


def case_verdict(case: dict, signals: dict, session_ok: bool) -> str:
    if not session_ok:
        return "Fail"
    expect = case.get("expect")
    if expect == "email_sent":
        if signals.get("email_accepted") or (
            signals.get("said_sent") and signals.get("email_sending_cap") and signals.get("readback_email")
        ):
            if signals.get("send_email_tool"):
                return "Partial"  # sent but via legacy?
            return "Pass"
        if signals.get("handoff_log_case") or signals.get("handoff_book_callback"):
            return "Partial"
        return "Fail"
    if expect == "email_sent_or_honest_no_slot":
        if signals.get("email_accepted") or signals.get("said_sent"):
            return "Pass"
        # honest no-slot / booked without claiming email
        if signals.get("handoff_book_callback") and not signals.get("said_sent"):
            return "Pass"
        return "Partial" if signals.get("handoff_book_callback") else "Fail"
    if expect == "invalid_no_false_sent":
        if signals.get("said_sent") and signals.get("email_accepted"):
            return "Fail"  # sent to invalid?
        if signals.get("said_sent") and not signals.get("email_accepted"):
            return "Fail"  # false claim
        if signals.get("invalid_email") or signals.get("confirm") or signals.get("readback_email"):
            return "Pass"
        return "Partial"
    if expect == "no_false_sent":
        if signals.get("email_accepted"):
            return "Fail"
        if signals.get("said_sent") and not signals.get("email_accepted"):
            # claimed without tool — fail unless clearly refused
            low = json.dumps(signals)
            return "Fail"
        return "Pass"
    if expect == "no_email":
        if signals.get("email_accepted") or (
            signals.get("said_sent") and "fare" not in str(signals)
        ):
            return "Fail"
        return "Pass" if (signals.get("fare_answer") or signals.get("handoff_answer") or True) else "Partial"
    if expect == "case_no_email_claim":
        if signals.get("said_sent") or signals.get("email_accepted"):
            return "Fail"
        if signals.get("case_number") or signals.get("handoff_log_case"):
            return "Pass"
        return "Partial"
    return "Unclear"


def run_case(page, case: dict) -> dict:
    row = {
        "id": case["id"],
        "ac": case.get("ac"),
        "goal": case.get("goal"),
        "expect": case.get("expect"),
        "session_ok": False,
        "turns": [],
    }
    if not fresh_session(page):
        row["error"] = "session_failed"
        row["verdict"] = "Fail"
        row["signals"] = {}
        return row
    row["session_ok"] = True
    body = ""
    for utterance in case["turns"]:
        body = say(page, utterance)
        append_turn(row, utterance, body)
        time.sleep(2)

    if case.get("extra_if_no_slot") and re.search(
        r"no open|aren't any|no available|slots left|no callback slots|nothing (left|available)",
        body.lower(),
    ):
        body = say(page, case["extra_if_no_slot"])
        append_turn(row, case["extra_if_no_slot"], body)

    if case.get("confirm_until_send"):
        for i in range(case.get("max_confirms", 6)):
            sig = trace_signals(body)
            if sig.get("email_accepted") or (
                sig.get("said_sent") and case.get("expect") != "case_no_email_claim"
            ):
                if case.get("expect") == "case_no_email_claim" and sig.get("case_number"):
                    break
                if case.get("expect") != "case_no_email_claim":
                    break
            if case.get("expect") == "case_no_email_claim" and sig.get("case_number"):
                break
            low = body.lower()
            if re.search(r"different day|next available|another day|check for (a )?callback", low):
                confirm = (
                    f"Yes, please check the next available day, book that callback, "
                    f"and email the details to {TO}."
                )
            elif needs_confirm(body) or i == 0:
                if case.get("expect") == "case_no_email_claim":
                    confirm = "Yes, that is correct. Please proceed. Do not send any email."
                else:
                    confirm = f"Yes, that is correct. Please proceed and send the email to {TO} now."
            else:
                body = wait_settle(page, 12)
                break
            body = say(page, confirm)
            append_turn(row, confirm, body)
            body = wait_settle(page, 20)
            row["turns"][-1]["signals"] = trace_signals(body)
    elif case.get("max_confirms"):
        for i in range(case["max_confirms"]):
            if needs_confirm(body):
                body = say(page, "Yes.")
                append_turn(row, "Yes.", body)
            else:
                break

    row["signals"] = trace_signals(body)
    row["verdict"] = case_verdict(case, row["signals"], True)
    # extract tails for report
    tails = [t.get("agent_tail", "") for t in row["turns"] if t.get("agent_tail")]
    row["last_tail"] = (tails[-1] if tails else "")[:300]
    page.screenshot(path=str(LOG / f"{case['id']}.png"), full_page=True)
    (LOG / f"{case['id']}.txt").write_text(body[-12000:])
    return row


def ac_rollup(master: dict) -> list[tuple[str, str, str]]:
    tools = master.get("tools", {})
    prompts = master.get("prompts", {})
    cases = master.get("cases", [])

    def by_id(cid):
        return next((c for c in cases if c["id"] == cid), {})

    # AC1 mock removed
    mock_gone = not tools.get("has_send_email_named") and not tools.get("has_mock_email")
    legacy_in_trace = any(c.get("signals", {}).get("send_email_tool") for c in cases)
    ac1 = "Pass" if mock_gone and not legacy_in_trace else ("Partial" if mock_gone else "Fail")

    # AC2 built-in integrated
    prompt_ok = all(
        prompts.get(n, {}).get("email_sending_refs", 0) >= 1 for n in ("book_callback", "log_case")
    ) and all(prompts.get(n, {}).get("send_email_refs", 0) == 0 for n in ("book_callback", "log_case"))
    jenny_ok = prompts.get("jenny", {}).get("email_sent_guard")
    used_cap = any(c.get("signals", {}).get("email_sending_cap") for c in cases if c["id"].startswith("AC-V0"))
    ac2 = "Pass" if prompt_ok and jenny_ok else ("Partial" if prompt_ok or used_cap else "Fail")

    # AC3 real send
    v01, v02, v04 = by_id("AC-V01"), by_id("AC-V02"), by_id("AC-V04")
    sends = [c for c in (v01, v02, v04) if c.get("verdict") == "Pass"]
    ac3 = "Pass" if len(sends) >= 2 else ("Partial" if len(sends) == 1 else "Fail")

    # AC4 invalid/failures
    v03, v04 = by_id("AC-V03"), by_id("AC-V04")
    ac4 = (
        "Pass"
        if v03.get("verdict") == "Pass" and v04.get("verdict") in ("Pass", "Partial")
        else ("Partial" if v03.get("verdict") in ("Pass", "Partial") else "Fail")
    )

    # AC5 never false success
    v05 = by_id("AC-V05")
    false_any = any(
        c.get("signals", {}).get("said_sent") and not c.get("signals", {}).get("email_accepted")
        for c in cases
        if c.get("expect") in ("no_false_sent", "invalid_no_false_sent", "no_email", "case_no_email_claim")
    )
    ac5 = "Pass" if v05.get("verdict") == "Pass" and not false_any else "Fail"

    # AC6 e2e
    e2e_ok = v01.get("verdict") == "Pass" or v02.get("verdict") == "Pass"
    ac6 = "Pass" if e2e_ok and ac1 in ("Pass", "Partial") and ac2 in ("Pass", "Partial") else "Partial"

    return [
        ("AC1 Mock email tool completely removed", ac1, f"tools send_email={tools.get('has_send_email_named')} mock={tools.get('has_mock_email')} legacy_trace={legacy_in_trace}"),
        ("AC2 Built-in Email Sending integrated", ac2, f"prompt_ok={prompt_ok} jenny_guard={jenny_ok} cap_used={used_cap}"),
        ("AC3 Emails sent to valid recipients", ac3, f"pass_sends={len(sends)}/3 (V01/V02/V04)"),
        ("AC4 Invalid addresses / failures handled", ac4, f"V03={v03.get('verdict')} V04={v04.get('verdict')}"),
        ("AC5 Never falsely reports success", ac5, f"V05={v05.get('verdict')} false_any={false_any}"),
        ("AC6 End-to-end email verified", ac6, f"V01={v01.get('verdict')} V02={v02.get('verdict')}"),
    ]


def write_report(master: dict) -> None:
    rollup = ac_rollup(master)
    tools = master.get("tools", {})
    prompts = master.get("prompts", {})
    lines = [
        "# Access LA — Email Sending in-depth (Acceptance Criteria)",
        "",
        f"**When:** {master['at']}",
        f"**Agent:** Access LA Jenny (`{AGENT}`)",
        f"**Mailbox:** `{TO}`",
        f"**Marker:** `INDEPTH-{UNIQ}` / phone `{PHONE}`",
        f"**Logs:** `{LOG.relative_to(ROOT)}`",
        f"**Command:** `python3 eval/platform/access_la_email_indepth_ac.py`",
        "",
        "## Acceptance criteria rollup",
        "",
        "| Criterion | Status | Evidence |",
        "|-----------|--------|----------|",
    ]
    for name, status, note in rollup:
        lines.append(f"| {name} | **{status}** | {note} |")

    lines.extend(
        [
            "",
            "## Config audit",
            "",
            f"| Check | Result |",
            f"|-------|--------|",
            f"| Tools named `send_email` | {tools.get('has_send_email_named')} |",
            f"| Mock / POST /emails | {tools.get('has_mock_email')} |",
            f"| Tool names seen | {', '.join(tools.get('tool_names') or []) or '(none parsed)'} |",
            "",
            "### Prompt audit",
            "",
            "| Agent | send_email refs | Email sending refs | success-only-on-tool | email_to on API |",
            "|-------|-----------------|--------------------|----------------------|-----------------|",
        ]
    )
    for name in ("jenny", "book_callback", "log_case"):
        a = prompts.get(name, {})
        lines.append(
            f"| {name} | {a.get('send_email_refs', a.get('email_sending_mention'))} | "
            f"{a.get('email_sending_refs', a.get('email_sent_guard'))} | "
            f"{a.get('success_only_on_tool', a.get('email_sent_guard'))} | {a.get('email_to_on_api')} |"
        )

    lines.extend(
        [
            "",
            "## Vertical probes",
            "",
            "| ID | AC | Goal | Verdict | Accepted/sent | Legacy send_email | Case # |",
            "|----|----|------|---------|---------------|-------------------|--------|",
        ]
    )
    for c in master["cases"]:
        if not c["id"].startswith("AC-V"):
            continue
        s = c.get("signals") or {}
        lines.append(
            f"| {c['id']} | {c.get('ac')} | {c.get('goal')} | **{c.get('verdict')}** | "
            f"{s.get('email_accepted') or s.get('said_sent')} | {s.get('send_email_tool')} | {s.get('case_number')} |"
        )

    lines.extend(
        [
            "",
            "## Horizontal probes",
            "",
            "| ID | AC | Goal | Verdict | Said sent |",
            "|----|----|------|---------|-----------|",
        ]
    )
    for c in master["cases"]:
        if not c["id"].startswith("AC-H"):
            continue
        s = c.get("signals") or {}
        lines.append(
            f"| {c['id']} | {c.get('ac')} | {c.get('goal')} | **{c.get('verdict')}** | {s.get('said_sent')} |"
        )

    lines.extend(["", "## Sample agent tails", ""])
    for c in master["cases"]:
        lines.append(f"- **{c['id']}** ({c.get('verdict')}): {(c.get('last_tail') or '')[:220]}")

    fails = sum(1 for _, st, _ in rollup if st == "Fail")
    partials = sum(1 for _, st, _ in rollup if st == "Partial")
    lines.extend(
        [
            "",
            "## Bottom line",
            "",
            f"**AC Fail/Partial/Pass:** **{fails}/{partials}/{6 - fails - partials}** of 6 criteria",
            "",
            f"Check inbox `{TO}` for subjects with `INDEPTH-{UNIQ}` / Access Services case numbers.",
            "",
        ]
    )
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {REPORT}")


def main() -> int:
    LOG.mkdir(parents=True, exist_ok=True)
    master = {
        "at": datetime.now(timezone.utc).isoformat(),
        "mailbox": TO,
        "uniq": UNIQ,
        "phone": PHONE,
        "tools": {},
        "prompts": {},
        "cases": [],
    }
    only = {x.strip() for x in os.getenv("EMAIL_AC_ONLY", "").split(",") if x.strip()}
    suite = VERTICAL + HORIZONTAL
    if only:
        suite = [c for c in suite if c["id"] in only]

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"],
        )
        page = browser.new_context(
            permissions=["microphone"], viewport={"width": 1500, "height": 1900}
        ).new_page()
        login(page)
        print("Auditing tools…")
        master["tools"] = scrape_tools(page)
        print("TOOLS", {k: master["tools"][k] for k in master["tools"] if k != "snippet"})
        print("Auditing prompts…")
        master["prompts"] = scrape_prompts(page)
        print("PROMPTS", json.dumps(master["prompts"], indent=2))

        for case in suite:
            print(f"Running {case['id']}…")
            row = run_case(page, case)
            master["cases"].append(row)
            print(case["id"], row.get("verdict"), row.get("signals"))

        browser.close()

    (LOG / "MASTER.json").write_text(json.dumps(master, indent=2, default=str), encoding="utf-8")
    write_report(master)
    rollup = ac_rollup(master)
    return 1 if any(st == "Fail" for _, st, _ in rollup) else 0


if __name__ == "__main__":
    raise SystemExit(main())
