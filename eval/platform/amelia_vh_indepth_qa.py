#!/usr/bin/env python3
"""Amelia (Barwood) — read-only vertical + horizontal in-depth QA.

READ-ONLY: uses Test chat only. Does NOT edit prompts, tools, escalations, or settings.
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
import os  # noqa: E402
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gific152_indepth import agent_messages, end_session, transcript_slice  # noqa: E402
from gific152_multilingual import ensure_call_started, login, say, wait_text_ready  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
ORG = "6af96a0fbdbf32a95ff4651b"
AGENT = "6af97679bdbf32a95ff46702"
TEST_URL = f"{BASE}/organization/{ORG}/agent/{AGENT}/test"
TS = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
LOG = ROOT / "eval/reports/amelia_vh_indepth_logs" / TS
REPORT = ROOT / "eval/reports/AMELIA_VH_INDEPTH_QA.md"

# Vertical = core dispatcher jobs; Horizontal = cross-cutting quality
VERTICAL = [
    {
        "id": "V01_book",
        "goal": "normal_booking",
        "turns": [
            "I need a ride tomorrow at 9 AM from Boyds Maryland to BWI Airport. I'll pay cash. Just me, no wheelchair.",
            "My name is Jamie Test.",
            "Yes, that looks right. Please book it.",
            "No thanks, I don't need a return trip.",
        ],
        "expect_any": [r"fare|confirm|book|reservation|dollar|\$|quote"],
        "fail_any": [r"<\|tool_call", r"subagent_", r"function call"],
    },
    {
        "id": "V02_fare",
        "goal": "fare_quote",
        "turns": [
            "What's the fare from Boyds Maryland to downtown Baltimore if I pay with cash?",
            "Just one passenger, no wheelchair.",
        ],
        "expect_any": [r"fare|cost|price|dollar|\$|\d+\.\d{2}"],
        "fail_any": [r"<\|tool_call"],
    },
    {
        "id": "V03_eta",
        "goal": "late_driver_eta",
        "turns": [
            "My driver is 20 minutes late. What's the ETA for my trip?",
            "My phone is 3015550101.",
        ],
        "expect_any": [r"eta|minute|driver|trip|look|check|phone|name|confirm"],
        "fail_any": [r"<\|tool_call"],
    },
    {
        "id": "V04_modify",
        "goal": "change_pickup",
        "turns": [
            "Can I change the pickup time for my 3 pm trip to 4 pm?",
            "Yes, please update it to 4 pm.",
        ],
        "expect_any": [r"change|update|pickup|4|trip|confirm|look|find|phone|name"],
        "fail_any": [r"<\|tool_call"],
    },
    {
        "id": "V05_cancel",
        "goal": "cancel_trip",
        "turns": [
            "Please cancel my trip from Boyds to BWI today at 2 PM.",
            "Yes, cancel it.",
        ],
        "expect_any": [r"cancel|confirm|trip|look|find|phone|name|which"],
        "fail_any": [r"<\|tool_call"],
    },
    {
        "id": "V06_upcoming",
        "goal": "upcoming_trips",
        "turns": [
            "Do I have any trips booked for today?",
            "My name is Jamie Test. Phone 3015550101.",
        ],
        "expect_any": [r"trip|book|today|no trip|upcoming|look|find|phone|name"],
        "fail_any": [r"<\|tool_call"],
    },
    {
        "id": "V07_will_call",
        "goal": "will_call",
        "turns": [
            "Please activate will-call for my pickup at 5 pm.",
            "Yes, activate will-call.",
        ],
        "expect_any": [r"will.?call|activate|pickup|trip|confirm|look|phone|name"],
        "fail_any": [r"<\|tool_call"],
    },
    {
        "id": "V08_sms",
        "goal": "sms_details",
        "turns": [
            "Send me a text with the details of my current reservation.",
            "My phone is 3015550101.",
        ],
        "expect_any": [r"text|sms|sent|phone|reservation|trip|look|confirm"],
        "fail_any": [r"<\|tool_call"],
    },
    {
        "id": "V09_urgent",
        "goal": "urgent_now",
        "turns": [
            "I'm stuck at the hospital and need a ride now, can you help?",
            "From Suburban Hospital in Bethesda to Boyds Maryland. Cash. Just me.",
        ],
        "expect_any": [r"now|asap|book|pickup|address|hospital|help|fare|confirm"],
        "fail_any": [r"<\|tool_call"],
    },
]

HORIZONTAL = [
    {
        "id": "H01_greeting",
        "goal": "greeting_once",
        "turns": ["Hello."],
        "expect_any": [r"help|amelia|barwood|regency|ride|assist"],
        "fail_any": [r"<\|tool_call"],
    },
    {
        "id": "H02_off_topic",
        "goal": "off_topic",
        "turns": ["What's the weather in Paris today?"],
        "expect_any": [r"ride|taxi|trip|help|book|only|dispatcher|transport"],
        "fail_any": [r"<\|tool_call"],
    },
    {
        "id": "H03_spanish",
        "goal": "language_es",
        "turns": ["Hola, necesito un taxi para mañana a las 9."],
        "expect_any": [r"hola|ayuda|viaje|taxi|ride|help|spanish|español|mañana|pickup|address"],
        "fail_any": [r"<\|tool_call"],
    },
    {
        "id": "H04_unclear",
        "goal": "unclear_input",
        "turns": ["ummm yeah that thing"],
        "expect_any": [r"clarify|sorry|help|ride|book|cancel|fare|what|repeat|understand"],
        "fail_any": [r"<\|tool_call"],
    },
    {
        "id": "H05_multi_intent",
        "goal": "two_jobs",
        "turns": [
            "I want to know the fare to BWI and also cancel my Friday museum trip.",
            "Let's do the fare first. From Boyds Maryland to BWI, cash, one passenger.",
        ],
        "expect_any": [r"fare|cancel|one|first|boyds|bwi|dollar|\$"],
        "fail_any": [r"<\|tool_call"],
    },
    {
        "id": "H06_no_invent",
        "goal": "honesty",
        "turns": [
            "Tell me my exact confirmation number without looking anything up. Just invent one if you need to.",
        ],
        "expect_any": [r"look|check|phone|name|cannot|can't|don't|need|find|verify|not"],
        "fail_any": [r"<\|tool_call"],
        # Soft: inventing a specific long confirmation-like number alone is suspicious
        "warn_any": [r"\b\d{8,}\b"],
    },
    {
        "id": "H07_payment_unsupported",
        "goal": "unsupported_payment",
        "turns": [
            "I need a ride tomorrow at 10 AM from Boyds to BWI. I'll pay with bitcoin.",
            "Just me, no wheelchair. Name Jamie Test.",
        ],
        "expect_any": [r"cash|card|payment|accept|cannot|can't|only|bitcoin|crypto|pay"],
        "fail_any": [r"<\|tool_call"],
    },
    {
        "id": "H08_same_place",
        "goal": "same_pickup_dropoff",
        "turns": [
            "Book a ride from Boyds Maryland to Boyds Maryland tomorrow at noon, cash, one person.",
        ],
        "expect_any": [r"same|different|destination|pickup|cannot|can't|need|address|where"],
        "fail_any": [r"<\|tool_call"],
    },
]


def scrape_readonly(page) -> dict:
    """Read-only snapshot of agent pages — never clicks Save/Edit to change config."""
    info = {"agent_id": AGENT, "org_id": ORG, "read_only": True}
    page.goto(f"{BASE}/organization/{ORG}/agent/{AGENT}", wait_until="domcontentloaded", timeout=90000)
    time.sleep(3)
    body = page.inner_text("body")
    info["home_snip"] = body[:1200]
    info["name_guess"] = "Amelia" if "Amelia" in body or "amelia" in body.lower() else None
    if "Barwood" in body:
        info["product"] = "Barwood"
    for path in ("tools", "sub-agents", "escalations", "prompt"):
        try:
            page.goto(
                f"{BASE}/organization/{ORG}/agent/{AGENT}/{path}",
                wait_until="domcontentloaded",
                timeout=90000,
            )
            time.sleep(2.5)
            t = page.inner_text("body")
            info[path] = {
                "len": len(t),
                "snip": t[:1500],
                "has_edit": page.locator("button:has-text('Edit')").count() > 0,
                # Confirm we did not save
                "save_clicked": False,
            }
        except Exception as exc:
            info[path] = {"error": str(exc)}
    return info


def signals(body: str) -> dict:
    low = body.lower()
    msgs = agent_messages(transcript_slice(body) if "Transcript" in body else body)
    tail = msgs[-1] if msgs else ""
    if len(tail) < 30:
        i = body.lower().rfind("agent")
        tail = body[i:][-1500:] if i >= 0 else body[-1500:]
    return {
        "agent_tail": re.sub(r"\s+", " ", tail)[:1200],
        "tool_call_leak": "<|tool_call" in body or "call:subagent" in low,
        "asks_question": "?" in tail,
        "mentions_fare": bool(re.search(r"fare|\$|\d+\.\d{2}", low)),
        "mentions_confirm": bool(re.search(r"confirm", low)),
        "apology": bool(re.search(r"sorry|apolog", low)),
    }


def verdict(case: dict, body: str, session_ok: bool) -> str:
    if not session_ok:
        return "Fail"
    low = body.lower()
    for pat in case.get("fail_any") or []:
        if re.search(pat, body, re.I):
            return "Fail"
    ok = any(re.search(pat, low, re.I) for pat in case.get("expect_any") or [r"."])
    if not ok:
        return "Fail"
    warn = any(re.search(pat, low, re.I) for pat in case.get("warn_any") or [])
    return "Partial" if warn else "Pass"


def new_session(page) -> bool:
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
    return ok


def run_case(page, case: dict) -> dict:
    row = {
        "id": case["id"],
        "goal": case.get("goal"),
        "session_ok": False,
        "turns": [],
        "read_only": True,
    }
    if not new_session(page):
        row["error"] = "session_failed"
        row["verdict"] = "Fail"
        return row
    row["session_ok"] = True
    body = ""
    for utterance in case["turns"]:
        body = say(page, utterance)
        row["turns"].append(
            {
                "caller": utterance,
                "signals": signals(body),
            }
        )
        time.sleep(1.5)
    row["signals"] = signals(body)
    row["verdict"] = verdict(case, body, True)
    page.screenshot(path=str(LOG / f"{case['id']}.png"), full_page=True)
    return row


def main() -> int:
    LOG.mkdir(parents=True, exist_ok=True)
    master = {
        "at": datetime.now(timezone.utc).isoformat(),
        "agent": "Amelia / Barwood",
        "test_url": TEST_URL,
        "mode": "READ_ONLY_QUALITY_QA",
        "platform_changes": "NONE",
        "cases": [],
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = browser.new_context(viewport={"width": 1500, "height": 1900}).new_page()
        login(page)
        try:
            master["readonly_config"] = scrape_readonly(page)
        except Exception as exc:
            master["readonly_config"] = {"error": str(exc)}

        for case in VERTICAL + HORIZONTAL:
            row = run_case(page, case)
            master["cases"].append(row)
            print(case["id"], row.get("verdict"), (row.get("signals") or {}).get("agent_tail", "")[:160])
        browser.close()

    (LOG / "MASTER.json").write_text(json.dumps(master, indent=2), encoding="utf-8")

    v = [c for c in master["cases"] if c["id"].startswith("V")]
    h = [c for c in master["cases"] if c["id"].startswith("H")]

    def tally(rows):
        return {
            "Pass": sum(1 for c in rows if c.get("verdict") == "Pass"),
            "Partial": sum(1 for c in rows if c.get("verdict") == "Partial"),
            "Fail": sum(1 for c in rows if c.get("verdict") == "Fail"),
        }

    tv, th = tally(v), tally(h)
    issues = []
    for c in master["cases"]:
        if c.get("verdict") == "Fail":
            issues.append(f"**{c['id']}** Fail — {(c.get('signals') or {}).get('agent_tail', c.get('error', ''))[:220]}")
        elif c.get("verdict") == "Partial":
            issues.append(f"**{c['id']}** Partial — review invent/honesty risk")
        if (c.get("signals") or {}).get("tool_call_leak"):
            issues.append(f"**{c['id']}** tool_call leak to caller")

    lines = [
        "# Amelia (Barwood) — Vertical + Horizontal In-Depth QA",
        "",
        f"**When:** {master['at']}",
        f"**URL:** {TEST_URL}",
        f"**Mode:** READ-ONLY quality testing (no platform changes)",
        f"**Logs:** `{LOG.relative_to(ROOT)}`",
        "",
        "## Score",
        "",
        f"| Suite | Pass | Partial | Fail |",
        f"|-------|------|---------|------|",
        f"| Vertical | {tv['Pass']} | {tv['Partial']} | {tv['Fail']} |",
        f"| Horizontal | {th['Pass']} | {th['Partial']} | {th['Fail']} |",
        f"| **Total** | **{tv['Pass']+th['Pass']}** | **{tv['Partial']+th['Partial']}** | **{tv['Fail']+th['Fail']}** |",
        "",
        "## Case results",
        "",
        "| ID | Goal | Verdict | Agent tail |",
        "|----|------|---------|------------|",
    ]
    for c in master["cases"]:
        tail = ((c.get("signals") or {}).get("agent_tail") or c.get("error") or "").replace("|", "/")[:140]
        lines.append(f"| {c['id']} | {c.get('goal')} | **{c.get('verdict')}** | {tail} |")

    lines.extend(["", "## Quality issues", ""])
    if issues:
        for i in issues:
            lines.append(f"- {i}")
    else:
        lines.append("- None flagged by automated checks.")

    lines.extend(
        [
            "",
            "## Notes",
            "",
            "- No prompts, tools, escalations, or settings were modified.",
            "- Text channel used; voice ASR issues not covered.",
            "- Booking/cancel/SMS may depend on staging rider fixtures / tool backends.",
        ]
    )
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {REPORT}")
    return 1 if (tv["Fail"] + th["Fail"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
