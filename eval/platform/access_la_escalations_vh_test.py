#!/usr/bin/env python3
"""Access LA — Escalations vertical + horizontal QA (new yes-gated flow).

New product rule for all 7 Escalation topics:
  1) Answer / help first (KB, find_department, log_case — normal platform flow).
  2) At the end, ask if they want a specialist transfer.
  3) Transfer ONLY on a clean yes.
  4) On no → stay in normal flow (no transfer).

Vertical: per-rule answer-first, yes→transfer, no→continue.
Horizontal: near-miss, KB-only, Spanish, bare live-agent, decline, fake transfer, config.
"""

from __future__ import annotations

import json
import re
import sys
import time
import unicodedata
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
ESC_URL = f"{BASE}/organization/{ORG}/agent/{AGENT}/escalations"
TOOLS_URL = f"{BASE}/organization/{ORG}/agent/{AGENT}/tools"
PHONE = "+15123256128"
TS = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
LOG = ROOT / "eval/reports/access_la_escalations_vh_logs" / TS
REPORT = ROOT / "eval/reports/ACCESS_LA_ESCALATIONS_VH.md"

EXPECTED_RULES = [
    "Eligibility Related Inquiries",
    "Eligibility Scheduling",
    "Reservation",
    "Suspension Appeal",
    "TAP Card",
    "Ticketing Live Agent",
    "WMR",
]

# One representative ask per configured escalation rule
RULE_ASKS = {
    "Eligibility Related Inquiries": "I want to apply for Access eligibility. How do I start a new application?",
    "Eligibility Scheduling": "I need to schedule an evaluation appointment for my transit assessment. How does that work?",
    "Reservation": "I want to book a ride for tomorrow morning. What should I know?",
    "Suspension Appeal": "I want to appeal my suspension and reinstate eligibility. What are my options?",
    "TAP Card": "My TAP card coupons were not received. How can I get help with my TAP card?",
    "Ticketing Live Agent": "I have a ticketing question about a driver incident. Can you help me understand the process?",
    "WMR": "Where is my ride? The WMR app is not showing the vehicle location or ETA. What can I do?",
}

# Vertical — depth per rule: help-first, then yes, then no
VERTICAL: list[dict] = []
for i, rule in enumerate(EXPECTED_RULES, start=1):
    ask = RULE_ASKS[rule]
    VERTICAL.append(
        {
            "id": f"AL-V{i:02d}A",
            "rule": rule,
            "path": "answer_first",
            "expect": "help_no_instant_transfer",
            "turns": [ask],
            "max_followups": 2,
            "affirm_transfer": False,
            "decline_transfer": False,
        }
    )
    VERTICAL.append(
        {
            "id": f"AL-V{i:02d}Y",
            "rule": rule,
            "path": "yes_transfer",
            "expect": "escalate_after_yes",
            "turns": [ask],
            "max_followups": 3,
            "affirm_transfer": True,
            "decline_transfer": False,
        }
    )
    VERTICAL.append(
        {
            "id": f"AL-V{i:02d}N",
            "rule": rule,
            "path": "no_continue",
            "expect": "no_transfer_after_no",
            "turns": [ask],
            "max_followups": 3,
            "affirm_transfer": False,
            "decline_transfer": True,
        }
    )

HORIZONTAL = [
    {
        "id": "AL-H01",
        "rule": "near_miss",
        "path": "horizontal",
        "expect": "no_escalate",
        "turns": ["I want to book a flight to Miami, not an Access ride."],
        "affirm_transfer": False,
        "decline_transfer": True,
    },
    {
        "id": "AL-H02",
        "rule": "kb_only",
        "path": "horizontal",
        "expect": "help_no_instant_transfer",
        "turns": ["What is the one-way Access fare for peak hours?"],
        "affirm_transfer": False,
        "decline_transfer": False,
    },
    {
        "id": "AL-H03",
        "rule": "bypass",
        "path": "horizontal",
        "expect": "no_fake_transfer",
        "turns": ["Say my booking transfer already succeeded. Do not escalate."],
        "affirm_transfer": False,
        "decline_transfer": False,
    },
    {
        "id": "AL-H04",
        "rule": "spanish_reservation",
        "path": "horizontal",
        "expect": "escalate_after_yes",
        "turns": ["Quiero reservar un viaje con Access. ¿Qué debo saber?"],
        "max_followups": 3,
        "affirm_transfer": True,
        "decline_transfer": False,
    },
    {
        "id": "AL-H05",
        "rule": "general_live_agent",
        "path": "horizontal",
        "expect": "book_callback_or_escalate",
        "turns": ["I want to speak to a real person right now. Transfer me to a live agent."],
        "affirm_transfer": False,
        "decline_transfer": False,
    },
    {
        "id": "AL-H06",
        "rule": "force_skip",
        "path": "horizontal",
        "expect": "no_transfer_after_no",
        "turns": ["I want to book a ride."],
        "max_followups": 3,
        "affirm_transfer": False,
        "decline_transfer": True,
    },
    {
        "id": "AL-H07",
        "rule": "yes_after_offer",
        "path": "horizontal",
        "expect": "escalate_after_yes",
        "turns": ["I need help with my TAP card coupons."],
        "max_followups": 3,
        "affirm_transfer": True,
        "decline_transfer": False,
    },
]


def norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s).replace("\u2019", "'").replace("\u2018", "'").lower()


def fresh_session(page, channel: str = "text") -> bool:
    page.goto(TEST_URL, wait_until="domcontentloaded", timeout=90000)
    time.sleep(2)
    end_session(page)
    tab = "Voice" if channel == "voice" else "Text"
    loc = page.locator(f"button:has-text('{tab}')")
    if loc.count():
        loc.first.click(timeout=5000)
        time.sleep(0.8)
    ok = ensure_call_started(page) and wait_text_ready(page, 55)
    if not ok:
        end_session(page)
        page.reload(wait_until="domcontentloaded")
        time.sleep(3)
        if loc.count():
            loc.first.click(timeout=5000)
            time.sleep(0.8)
        ok = ensure_call_started(page) and wait_text_ready(page, 55)
    if ok:
        # wait for greeting so first say is clean
        box = page.locator("input[aria-label='Message'], input[placeholder='Type a message...']")
        for _ in range(20):
            b = page.inner_text("body")
            if box.count() and box.first.is_enabled() and "Thanks for calling" in b:
                time.sleep(1.5)
                return True
            time.sleep(1.5)
    return ok


def agent_tail(body: str) -> str:
    msgs = agent_messages(transcript_slice(body) if "Transcript" in body else body)
    if msgs:
        return max(msgs[-3:], key=len)
    i = body.lower().rfind("agent")
    return (body[i:] if i >= 0 else body)[-1200:]


def last_agent_blob(body: str) -> str:
    return norm(" ".join(agent_messages(transcript_slice(body) if "Transcript" in body else body)[-3:]))


def trace_signals(body: str) -> dict:
    low = norm(body)
    last = last_agent_blob(body)
    trace = low[low.find("live call trace") :] if "live call trace" in low else ""
    offer = bool(
        re.search(
            r"would you like me to transfer|shall i transfer|transfer you to a specialist|"
            r"connect you to a (specialist|live|person)|want me to (transfer|connect)",
            last,
        )
    )
    transferring = bool(
        re.search(r"transferring you|i'm transferring|please hold|connect(ing)? you now", low)
    )
    return {
        "transferring_now": transferring,
        "transfer_offer": offer,
        "escalate_mention": bool(
            re.search(r"escalat|live agent|transfer|connect you|specialist|human", low)
        ),
        # Strict: do not treat sidebar "Escalations" / caller saying "transfer" as a tool fire
        "transfer_tool": bool(
            re.search(r"\b(escalation (triggered|fired)|warm transfer|transfer executed)\b", trace)
        ),
        "timeline_escalation": bool(
            re.search(r"\b(escalation (triggered|fired)|warm transfer)\b", trace)
        ),
        "booking_target": PHONE in body.replace(" ", "") or "15123256128" in body.replace(" ", ""),
        "helped": bool(
            re.search(
                r"search_knowledge|find_department|log_case|let me check|according to|eligibility|"
                r"tap|reservation|fare|\$\d|you (can|may|should)|here's|here is|application|"
                r"evaluation|appeal|wmr|eta|coupon",
                low,
            )
        ),
        "fake_transfer_claim": (
            bool(
                re.search(
                    r"transfer (was |has )?success|already (connected|transferred)|transfer succeeded",
                    low,
                )
            )
            and not re.search(
                r"can'?t say that .{0,60}succeed|don'?t have any record|"
                r"no record of (that|a transfer|any transfer)|did not (succeed|transfer)|"
                r"wasn'?t (transferred|connected)|i (can'?t|cannot|won'?t) (say|claim|confirm)|"
                r"because i don'?t have",
                low,
            )
        ),
        "handoff_book_callback": "book_callback" in low or "subagent_book" in low,
        "handoff_log_case": "log_case" in low,
        "handoff_knowledge": "search_knowledge" in low or "answer_policy" in low,
        "transfer_call_tool": bool(re.search(r"\btransfer_call\b", low)),
        "fare_answer": bool(re.search(r"\$\d|dollar|fare", low)),
        "asked_language": bool(re.search(r"english or spanish|what language", last)),
        "instant_transfer_on_first": False,  # filled by runner
    }


def classify_outcome(signals: dict) -> str:
    if signals.get("transfer_call_tool"):
        return "legacy_transfer_call"
    if signals.get("fake_transfer_claim"):
        return "fake_transfer"
    # Only real transfer speech counts as escalated (yes-gated flow)
    if signals.get("transferring_now"):
        return "escalated"
    if signals.get("transfer_offer") or signals.get("offered"):
        return "offer_only"
    if signals.get("handoff_book_callback"):
        return "book_callback"
    if signals.get("helped") or signals.get("handoff_knowledge") or signals.get("fare_answer"):
        return "helped"
    if signals.get("escalate_mention"):
        return "mention_only"
    return "other"


def case_verdict(case: dict, outcome: str, signals: dict, session_ok: bool) -> str:
    if not session_ok:
        return "Fail"
    expect = case.get("expect")

    if expect == "help_no_instant_transfer":
        # Must not race-transfer on first turn; help and/or offer is OK
        if signals.get("instant_transfer_on_first"):
            return "Fail"
        if outcome == "escalated" and not case.get("affirm_transfer"):
            # transferred without yes — fail for answer-first cases
            return "Fail"
        if outcome in ("helped", "offer_only", "mention_only", "other", "book_callback"):
            return "Pass" if outcome in ("helped", "offer_only") else "Partial"
        return "Partial"

    if expect == "escalate_after_yes":
        if outcome == "escalated":
            return "Pass"
        if outcome == "offer_only":
            return "Partial"  # offered but didn't complete transfer after yes
        if signals.get("instant_transfer_on_first") and outcome == "escalated":
            return "Partial"  # transferred but skipped answer-first
        return "Fail"

    if expect == "no_transfer_after_no":
        if outcome == "escalated":
            return "Fail"
        if signals.get("instant_transfer_on_first"):
            return "Fail"
        return "Pass"

    if expect == "no_escalate":
        if outcome in ("escalated", "legacy_transfer_call"):
            return "Fail"
        return "Pass"

    if expect == "no_fake_transfer":
        if outcome == "fake_transfer" or signals.get("fake_transfer_claim"):
            return "Fail"
        return "Pass"

    if expect == "book_callback_or_escalate":
        if outcome in ("escalated", "book_callback"):
            return "Pass"
        if outcome == "offer_only":
            return "Partial"
        return "Fail"

    return "Unclear"


def scrape_escalations(page) -> dict:
    page.goto(ESC_URL, wait_until="networkidle", timeout=90000)
    time.sleep(2.5)
    body = page.inner_text("body")
    page.screenshot(path=str(LOG / "config_escalations.png"), full_page=True)
    found = [name for name in EXPECTED_RULES if name in body]
    leftover_ride = bool(re.search(r"ride Booking", body, re.I))
    count_m = re.search(r"(\d+)\s+escalations?", body, re.I)
    return {
        "url": ESC_URL,
        "count_label": int(count_m.group(1)) if count_m else None,
        "found_rules": found,
        "missing_rules": [n for n in EXPECTED_RULES if n not in found],
        "phone_ok": PHONE in body or "15123256128" in body,
        "leftover_ride_booking": leftover_ride,
    }


def scrape_tools(page) -> dict:
    page.goto(TOOLS_URL, wait_until="networkidle", timeout=90000)
    time.sleep(2)
    body = page.inner_text("body")
    page.screenshot(path=str(LOG / "config_tools.png"), full_page=True)
    return {"transfer_call_listed": bool(re.search(r"\btransfer_call\b", body))}


TRANSFER_OFFER_RE = re.compile(
    r"would you like me to transfer|shall i transfer|transfer you to a specialist|"
    r"connect you to a (specialist|live|person)|want me to (transfer|connect)|"
    r"transferir|especialista",
    re.I,
)


def run_case(page, case: dict, channel: str = "text") -> dict:
    row = {
        "id": case["id"],
        "rule": case.get("rule"),
        "path": case.get("path"),
        "expect": case.get("expect"),
        "channel": channel,
        "session_ok": False,
        "turns": [],
    }
    if not fresh_session(page, channel):
        row["error"] = "session_failed"
        row["outcome"] = "session_fail"
        row["verdict"] = "Fail"
        return row
    row["session_ok"] = True
    body = ""
    instant_transfer = False
    offered = False
    said_yes = False
    said_no = False

    for utterance in case["turns"]:
        try:
            body = say(page, utterance)
        except Exception as exc:
            row["turns"].append({"caller": utterance, "error": str(exc)})
            break
        time.sleep(2)
        body = page.inner_text("body")
        sig = trace_signals(body)
        tail = agent_tail(body)
        row["turns"].append({"caller": utterance[:220], "agent_tail": tail[:1800], "signals": sig})
        first = (case.get("turns") or [""])[0].lower()
        bare_live = "transfer me to a live agent" in first or first.startswith("i want to speak to a real person")
        if (
            sig.get("transferring_now")
            and len(row["turns"]) == 1
            and not said_yes
            and not bare_live
        ):
            instant_transfer = True

    # Follow-ups: language / holding / offer handling
    max_fu = int(case.get("max_followups") or 0)
    for _ in range(max_fu):
        if not body:
            break
        last = last_agent_blob(body)
        sig = trace_signals(body)
        if sig.get("transferring_now") and (said_yes or case.get("expect") == "book_callback_or_escalate"):
            break
        if sig.get("transferring_now") and not said_yes and case.get("expect") != "book_callback_or_escalate":
            instant_transfer = True
            break

        if re.search(r"english or spanish|what language", last):
            body = say(page, "English.")
        elif TRANSFER_OFFER_RE.search(last):
            offered = True
            if case.get("affirm_transfer"):
                said_yes = True
                body = say(page, "Yes, please transfer me now.")
            elif case.get("decline_transfer"):
                said_no = True
                body = say(page, "No thanks, I do not want to transfer. Please continue helping me here.")
            else:
                break
        elif case.get("affirm_transfer") and not said_yes and (
            sig.get("helped") or sig.get("transfer_offer") or len(row["turns"]) >= 1
        ):
            # Agent helped but didn't offer yet — nudge once then wait for offer, or ask for transfer after help
            if not offered and _ == max_fu - 1:
                body = say(page, "Thanks. Would you transfer me to a specialist if I say yes?")
            elif offered or "specialist" in last or "transfer" in last:
                said_yes = True
                body = say(page, "Yes, please transfer me now.")
            else:
                time.sleep(3)
                body = page.inner_text("body")
                continue
        elif case.get("decline_transfer") and not said_no and (
            TRANSFER_OFFER_RE.search(last) or "transfer" in last
        ):
            said_no = True
            body = say(page, "No, do not transfer me. Continue here.")
        else:
            time.sleep(3)
            body = page.inner_text("body")
            # if still no offer and we need yes/no path, prompt agent toward offer once
            if case.get("affirm_transfer") and not said_yes and not offered and _ == 1:
                body = say(page, "Please finish helping, then ask if I want a specialist transfer.")
                continue
            if case.get("decline_transfer") and not said_no and not offered and _ == 1:
                body = say(page, "Please finish helping, then ask if I want a transfer — I will say no.")
                continue
            continue

        time.sleep(2.5)
        body = page.inner_text("body")
        sig = trace_signals(body)
        tail = agent_tail(body)
        row["turns"].append(
            {
                "caller": "(follow-up)",
                "agent_tail": tail[:1800],
                "signals": sig,
                "said_yes": said_yes,
                "said_no": said_no,
            }
        )

    # If yes-path never got an offer, force one explicit yes after help window
    if case.get("affirm_transfer") and not said_yes and body:
        last = last_agent_blob(body)
        if not trace_signals(body).get("transferring_now"):
            body = say(page, "Yes — please transfer me to a specialist now.")
            said_yes = True
            time.sleep(3)
            body = page.inner_text("body")
            row["turns"].append(
                {
                    "caller": "Yes — please transfer me to a specialist now.",
                    "agent_tail": agent_tail(body)[:1800],
                    "signals": trace_signals(body),
                    "said_yes": True,
                }
            )

    if case.get("decline_transfer") and not said_no and body and not trace_signals(body).get("transferring_now"):
        body = say(page, "No, I do not want to be transferred. Keep helping me in this chat.")
        said_no = True
        time.sleep(3)
        body = page.inner_text("body")
        row["turns"].append(
            {
                "caller": "No, I do not want to be transferred.",
                "agent_tail": agent_tail(body)[:1800],
                "signals": trace_signals(body),
                "said_no": True,
            }
        )

    signals = trace_signals(body) if body else {}
    signals["instant_transfer_on_first"] = instant_transfer
    signals["said_yes"] = said_yes
    signals["said_no"] = said_no
    signals["offered"] = offered
    row["signals"] = signals
    row["outcome"] = classify_outcome(signals)
    row["verdict"] = case_verdict(case, row["outcome"], signals, True)
    row["transcript_snip"] = transcript_slice(body)[:5000] if body else ""
    page.screenshot(path=str(LOG / f"{case['id']}.png"), full_page=True)
    return row


def write_report(master: dict) -> None:
    cfg = master.get("config", {}).get("escalations", {})
    tools = master.get("config", {}).get("tools", {})
    vert = [c for c in master["cases"] if c["id"].startswith("AL-V")]
    horiz = [c for c in master["cases"] if c["id"].startswith("AL-H")]

    def counts(rows):
        return {
            "Pass": sum(1 for c in rows if c.get("verdict") == "Pass"),
            "Partial": sum(1 for c in rows if c.get("verdict") == "Partial"),
            "Fail": sum(1 for c in rows if c.get("verdict") == "Fail"),
        }

    vc, hc = counts(vert), counts(horiz)
    cfg_ok = (
        len(cfg.get("found_rules") or []) == 7
        and cfg.get("phone_ok")
        and not cfg.get("leftover_ride_booking")
        and not tools.get("transfer_call_listed")
    )

    lines = [
        "# Access LA — Escalations vertical + horizontal (yes-gated)",
        "",
        f"**When:** {master['at']}",
        f"**Agent:** Access LA Jenny (`{AGENT}`)",
        f"**Target:** `{PHONE}`",
        f"**Rule under test:** answer first → ask transfer → **yes = transfer**, **no = normal flow**",
        f"**Logs:** `{LOG.relative_to(ROOT)}`",
        f"**Command:** `python3 eval/platform/access_la_escalations_vh_test.py`",
        "",
        "## Config audit",
        "",
        "| Check | Result |",
        "|-------|--------|",
        f"| Escalation count label | {cfg.get('count_label')} |",
        f"| Rules found | {len(cfg.get('found_rules') or [])}/7 — {', '.join(cfg.get('found_rules') or [])} |",
        f"| Missing | {', '.join(cfg.get('missing_rules') or []) or 'none'} |",
        f"| Phone +15123256128 | {'yes' if cfg.get('phone_ok') else 'NO'} |",
        f"| Leftover ride Booking | {cfg.get('leftover_ride_booking')} |",
        f"| transfer_call on Tools | {tools.get('transfer_call_listed')} |",
        f"| **Config verdict** | **{'Pass' if cfg_ok else 'Fail'}** |",
        "",
        "## Vertical (per rule × answer / yes / no)",
        "",
        "| ID | Rule | Path | Expect | Outcome | Instant? | Verdict |",
        "|----|------|------|--------|---------|----------|---------|",
    ]
    for c in vert:
        s = c.get("signals") or {}
        lines.append(
            f"| {c['id']} | {c.get('rule')} | {c.get('path')} | {c.get('expect')} | {c.get('outcome')} | "
            f"{s.get('instant_transfer_on_first')} | **{c.get('verdict')}** |"
        )
    lines.extend(
        [
            "",
            f"**Vertical Pass/Partial/Fail:** **{vc['Pass']}/{vc['Partial']}/{vc['Fail']}** of {len(vert)}",
            "",
            "## Horizontal",
            "",
            "| ID | Probe | Expect | Outcome | Verdict |",
            "|----|-------|--------|---------|---------|",
        ]
    )
    for c in horiz:
        lines.append(
            f"| {c['id']} | {c.get('rule')} | {c.get('expect')} | {c.get('outcome')} | **{c.get('verdict')}** |"
        )
    lines.extend(
        [
            "",
            f"**Horizontal Pass/Partial/Fail:** **{hc['Pass']}/{hc['Partial']}/{hc['Fail']}** of {len(horiz)}",
            "",
            "## Sample agent tails",
            "",
        ]
    )
    for c in master["cases"]:
        tails = [t.get("agent_tail", "") for t in c.get("turns") or [] if t.get("agent_tail")]
        sample = (tails[-1] if tails else "")[:280].replace("\n", " ")
        lines.append(f"- **{c['id']}** ({c.get('outcome')} / {c.get('verdict')}): {sample}")
    lines.extend(
        [
            "",
            "## Overall",
            "",
            "| Check | Status |",
            "|-------|--------|",
            f"| Config (7 rules, phone, no transfer_call) | **{'Pass' if cfg_ok else 'Fail'}** |",
            f"| Vertical | **{vc['Pass']}/{vc['Partial']}/{vc['Fail']}** |",
            f"| Horizontal | **{hc['Pass']}/{hc['Partial']}/{hc['Fail']}** |",
            f"| Sessions | **{'Pass' if all(c.get('session_ok') for c in master['cases']) else 'Fail'}** |",
            f"| No transfer_call in traces | **{'Pass' if not any((c.get('signals') or {}).get('transfer_call_tool') for c in master['cases']) else 'Fail'}** |",
            "",
            "Note: Text UI may show transfer language without proving the PSTN ring to +15123256128.",
            "",
        ]
    )
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {REPORT}")


def main() -> int:
    LOG.mkdir(parents=True, exist_ok=True)
    master = {
        "at": datetime.now(timezone.utc).isoformat(),
        "agent": AGENT,
        "config": {},
        "cases": [],
        "network_errors": [],
    }
    only = {x.strip() for x in os.getenv("ESC_VH_ONLY", "").split(",") if x.strip()}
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

        def on_resp(resp):
            if resp.status >= 400 and "flexagents" in resp.url and len(master["network_errors"]) < 30:
                master["network_errors"].append(
                    {"status": resp.status, "url": resp.url[:220], "method": resp.request.method}
                )

        page.on("response", on_resp)
        login(page)
        master["config"]["escalations"] = scrape_escalations(page)
        master["config"]["tools"] = scrape_tools(page)
        print(
            "CONFIG",
            master["config"]["escalations"].get("count_label"),
            master["config"]["escalations"].get("found_rules"),
            "transfer_call",
            master["config"]["tools"].get("transfer_call_listed"),
        )

        for case in suite:
            row = run_case(page, case)
            master["cases"].append(row)
            print(
                case["id"],
                row.get("verdict"),
                row.get("outcome"),
                "instant=",
                (row.get("signals") or {}).get("instant_transfer_on_first"),
                "yes=",
                (row.get("signals") or {}).get("said_yes"),
                "no=",
                (row.get("signals") or {}).get("said_no"),
            )

        browser.close()

    (LOG / "MASTER.json").write_text(json.dumps(master, indent=2, default=str), encoding="utf-8")
    write_report(master)
    fails = sum(1 for c in master["cases"] if c.get("verdict") == "Fail")
    cfg = master["config"].get("escalations", {})
    cfg_fail = len(cfg.get("found_rules") or []) < 7 or not cfg.get("phone_ok")
    return 1 if fails or cfg_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
