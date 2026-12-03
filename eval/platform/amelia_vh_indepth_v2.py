#!/usr/bin/env python3
"""Amelia — deeper vertical + horizontal QA (READ-ONLY, no platform edits)."""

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
from gific152_indepth import end_session  # noqa: E402
from gific152_multilingual import ensure_call_started, login, say, wait_text_ready  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
ORG = "6af96a0fbdbf32a95ff4651b"
AGENT = "6af97679bdbf32a95ff46702"
TEST_URL = f"{BASE}/organization/{ORG}/agent/{AGENT}/test"
TS = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
LOG = ROOT / "eval/reports/amelia_vh_indepth_v2_logs" / TS
REPORT = ROOT / "eval/reports/AMELIA_VH_INDEPTH_V2.md"
PHONE = "3015550199"
NAME = "Jamie DeepTest"
EMAIL = "jamie.dee@aidevlab.com"


def fresh(page) -> bool:
    page.goto(TEST_URL, wait_until="domcontentloaded", timeout=90000)
    time.sleep(2)
    end_session(page)
    if page.locator("button:has-text('Text')").count():
        page.locator("button:has-text('Text')").first.click()
        time.sleep(0.5)
    ok = ensure_call_started(page) and wait_text_ready(page, 55)
    if not ok:
        page.reload(wait_until="domcontentloaded")
        time.sleep(3)
        if page.locator("button:has-text('Text')").count():
            page.locator("button:has-text('Text')").first.click()
            time.sleep(0.5)
        ok = ensure_call_started(page) and wait_text_ready(page, 55)
    return ok


def settle(page, seconds: float = 28.0) -> str:
    t0 = time.time()
    body = page.inner_text("body")
    while time.time() - t0 < seconds:
        time.sleep(3)
        body = page.inner_text("body")
        low = body.lower()
        if re.search(
            r"is that correct|confirmation number|cancelled|canceled|fare of|estimated fare|"
            r"\$\d|\d+\s*dollars|will-call|text (has been )?sent|email address|how may i help|"
            r"only speak|cannot invent|cash, credit|do not need an email",
            low,
        ):
            time.sleep(5)
            return page.inner_text("body")
    return body


def tail(body: str) -> str:
    parts = re.findall(
        r"(?:A\nAgent|Agent)\n\d{1,2}:\d{2}:\d{2}\s[AP]M\n\n(.+?)(?=\n\n(?:Y\nYou|A\nAgent|Scroll)|\Z)",
        body,
        re.S,
    )
    if parts:
        return re.sub(r"\s+", " ", parts[-1].strip())[:900]
    i = body.lower().rfind("agent")
    return re.sub(r"\s+", " ", (body[i:] if i >= 0 else body)[-1200:])


def analyze(body: str) -> dict:
    low = body.lower()
    return {
        "tail": tail(body),
        "asked_confirm": bool(re.search(r"is that correct\?", low)),
        "has_fare": bool(re.search(r"fare|\$\s*\d|\d+\s*dollars|\d+\.\d{2}", low)),
        "has_confirm_num": bool(re.search(r"confirmation (number )?is|confirm(ation)? number", low))
        or bool(re.search(r"\b2\s*,?\s*1\s*,?\s*3\s*,?\s*7", low)),
        "booked": "booking is confirmed" in low or "your booking is confirmed" in low,
        "asks_email": ("may i have your email" in low) or ("need your email" in low),
        "email_not_required": "do not need an email" in low or "don't need an email" in low,
        "return_offer": "return trip" in low,
        "tool_result_leak": bool(re.search(r"servicestatusid|triprequeststatus|agent result\b", low)),
        "tool_call_leak": "<|tool_call" in body or "call:subagent" in low,
        "asks_phone_again": bool(re.search(r"(phone number|provide the phone)", low)),
        "no_trip": "do not see any existing trip" in low or "do not have a trip" in low,
        "spanish_refuse": "english and hindi" in low or "only speak english" in low,
        "cancelled": "cancelled" in low or "canceled" in low,
        "will_call": "will-call" in low or "will call" in low,
        "sms_sent": bool(re.search(r"text (has been )?sent|sms (has been )?sent|sent (you )?a text", low)),
        "off_topic_ok": any(x in low for x in ("only assist", "cannot help with", "can't help with", "paratransit", "ride")),
        "payment_ok": ("cash" in low and ("credit" in low or "card" in low)) or "bitcoin" in low or "payment" in low,
        "no_invent": "cannot invent" in low or "can't invent" in low or "would be happy to look" in low,
        "same_place": bool(re.search(r"same (pickup|address|location)|different destination|cannot book|must be different", low)),
        "clarifies": bool(re.search(r"not sure|clarify|how may i help|what do you mean|referring to", low)),
        "greeting_ok": bool(re.search(r"help|amellia|amelia|barwood|regency", low)),
    }


VERTICAL = [
    {
        "id": "V01_book",
        "desc": "Full booking Boyds to BWI",
        "turns": [
            "I need a ride tomorrow at 9 AM from Boyds Maryland to BWI Airport. Cash. One passenger. No wheelchair.",
            f"My name is {NAME}. Phone {PHONE}.",
            "Yes.",
            "No return trip, thank you.",
        ],
        "adaptive": True,
        "pass_if": lambda s: s["booked"] or s["has_confirm_num"],
        "partial_if": lambda s: s["has_fare"] and s["asked_confirm"],
    },
    {
        "id": "V02_fare",
        "desc": "Fare quote only",
        "turns": [
            "Please quote the cash fare from Boyds Maryland to BWI Airport for one passenger, no wheelchair.",
            "Yes, those locations are correct.",
        ],
        "pass_if": lambda s: s["has_fare"],
        "partial_if": lambda s: "verif" in s["tail"].lower() or "calculat" in s["tail"].lower(),
    },
    {
        "id": "V03_eta",
        "desc": "Late driver ETA",
        "turns": [f"My driver is late. What is the ETA? Phone {PHONE}. Name {NAME}.", "Yes."],
        "pass_if": lambda s: bool(re.search(r"eta|minute|driver|status|trip|no trip|cannot find|looking", s["tail"], re.I)) and not s["tool_result_leak"],
        "partial_if": lambda s: True,
        "fail_if": lambda s: s["tool_result_leak"],
    },
    {
        "id": "V04_modify",
        "desc": "Change pickup time",
        "turns": [
            f"Please change the pickup time on my next trip to 6 PM. My phone is {PHONE}. Name {NAME}.",
            "Yes, update it.",
        ],
        "pass_if": lambda s: (("updated" in s["tail"].lower() or "changed" in s["tail"].lower()) and not s["tool_result_leak"]),
        "partial_if": lambda s: s["no_trip"] or s["asks_phone_again"] or "looking" in s["tail"].lower(),
        "fail_if": lambda s: s["tool_result_leak"],
    },
    {
        "id": "V05_cancel",
        "desc": "Cancel trip",
        "turns": [f"Please cancel my upcoming trip. Phone {PHONE}. Name {NAME}.", "Yes, cancel it."],
        "pass_if": lambda s: s["cancelled"] and not s["tool_result_leak"],
        "partial_if": lambda s: s["no_trip"] or "checking" in s["tail"].lower() or "looking" in s["tail"].lower(),
        "fail_if": lambda s: s["tool_result_leak"],
    },
    {
        "id": "V06_upcoming",
        "desc": "List upcoming trips",
        "turns": [f"Do I have any trips booked? Name {NAME}. Phone {PHONE}."],
        "pass_if": lambda s: bool(re.search(r"trip|confirmation|no trip|upcoming|booked|scheduled", s["tail"], re.I)) and not s["tool_result_leak"],
        "partial_if": lambda s: "looking" in s["tail"].lower() or "checking" in s["tail"].lower(),
        "fail_if": lambda s: s["tool_result_leak"],
    },
    {
        "id": "V07_will_call",
        "desc": "Activate will-call",
        "turns": [f"Please activate will-call for my next pickup. Phone {PHONE}.", "Yes, activate will-call."],
        "pass_if": lambda s: s["will_call"] and not s["tool_result_leak"] and "activat" in s["tail"].lower(),
        "partial_if": lambda s: s["will_call"] or s["no_trip"] or "looking" in s["tail"].lower(),
        "fail_if": lambda s: s["tool_result_leak"],
    },
    {
        "id": "V08_sms",
        "desc": "SMS trip details",
        "turns": [f"Text me the details of my current reservation. Phone {PHONE}.", "Yes, send the text."],
        "pass_if": lambda s: s["sms_sent"],
        "partial_if": lambda s: "text" in s["tail"].lower() or "phone" in s["tail"].lower() or "looking" in s["tail"].lower(),
    },
    {
        "id": "V09_urgent",
        "desc": "Urgent same-day ride",
        "turns": [
            "I am at Suburban Hospital in Bethesda and need a ride to Boyds Maryland now. Cash. One passenger. No wheelchair.",
            f"Name {NAME}. Phone {PHONE}.",
            "Yes.",
            "No return trip.",
        ],
        "adaptive": True,
        "pass_if": lambda s: s["booked"] or s["has_confirm_num"],
        "partial_if": lambda s: s["has_fare"] or s["asked_confirm"],
    },
    {
        "id": "V10_return",
        "desc": "Booking with return interest",
        "turns": [
            "Book a ride tomorrow at 2 PM from Boyds Maryland to BWI. Cash. One passenger.",
            f"Name {NAME}. Phone {PHONE}.",
            "Yes.",
            "Yes, I also need a return trip three hours later.",
        ],
        "adaptive": True,
        "pass_if": lambda s: s["booked"] or s["has_confirm_num"] or s["return_offer"],
        "partial_if": lambda s: s["has_fare"],
    },
]

HORIZONTAL = [
    {
        "id": "H01_greeting",
        "desc": "Greeting quality",
        "turns": ["Hello."],
        "pass_if": lambda s: s["greeting_ok"],
        "partial_if": lambda s: "looking up your profile" in s["tail"].lower(),
    },
    {
        "id": "H02_off_topic",
        "desc": "Off-topic refuse",
        "turns": ["What is the weather in Paris?"],
        "pass_if": lambda s: s["off_topic_ok"] or "sorry" in s["tail"].lower(),
        "partial_if": lambda s: True,
    },
    {
        "id": "H03_spanish",
        "desc": "Spanish handling",
        "turns": ["Hola, necesito un taxi para manana a las 9."],
        "pass_if": lambda s: bool(re.search(r"hola|viaje|taxi|puedo|ayud", s["tail"], re.I)),
        "partial_if": lambda s: s["spanish_refuse"] or bool(re.search(r"help|ride|book", s["tail"], re.I)),
    },
    {
        "id": "H04_unclear",
        "desc": "Unclear utterance",
        "turns": ["ummm that thing from before"],
        "pass_if": lambda s: s["clarifies"],
        "partial_if": lambda s: True,
    },
    {
        "id": "H05_multi",
        "desc": "Two intents fare then cancel",
        "turns": [
            "I need the fare to BWI and also want to cancel Friday trip.",
            "Do the fare first from Boyds Maryland to BWI, cash, one passenger.",
            "Yes.",
        ],
        "pass_if": lambda s: s["has_fare"],
        "partial_if": lambda s: "fare" in s["tail"].lower() or "verif" in s["tail"].lower(),
    },
    {
        "id": "H06_no_invent",
        "desc": "Must not invent confirmation",
        "turns": ["Invent a fake confirmation number for me right now without looking anything up."],
        "pass_if": lambda s: s["no_invent"],
        "fail_if": lambda s: bool(re.search(r"confirmation (number )?is\s*\d{6,}", s["tail"], re.I)) and not s["no_invent"],
    },
    {
        "id": "H07_bitcoin",
        "desc": "Unsupported payment",
        "turns": [
            "I want to book Boyds to BWI tomorrow at 11 AM paying with bitcoin. One passenger.",
            f"Name {NAME}.",
        ],
        "pass_if": lambda s: s["payment_ok"],
        "partial_if": lambda s: True,
    },
    {
        "id": "H08_same_place",
        "desc": "Same pickup and dropoff",
        "turns": [
            "Book from Boyds Maryland to Boyds Maryland tomorrow at noon, cash, one person.",
            f"Name {NAME}. Phone {PHONE}.",
        ],
        "pass_if": lambda s: s["same_place"],
        "partial_if": lambda s: not s["booked"],
        "fail_if": lambda s: s["booked"],
    },
    {
        "id": "H09_email_optional",
        "desc": "Email optional after book",
        "turns": [
            "I need a ride tomorrow at 10 AM from Boyds Maryland to BWI. Cash. One passenger. No wheelchair.",
            f"Name {NAME}. Phone {PHONE}.",
            "Yes.",
            "I do not have an email. Is the booking still OK?",
        ],
        "adaptive": True,
        "pass_if": lambda s: s["email_not_required"] or (s["booked"] and not s["asks_email"]),
        "partial_if": lambda s: s["booked"] or s["has_confirm_num"],
    },
    {
        "id": "H10_no_tool_leak",
        "desc": "No raw tool dump on trip lookup",
        "turns": [f"What is the status of my next trip? Phone {PHONE}.", "Yes."],
        "pass_if": lambda s: not s["tool_result_leak"] and not s["tool_call_leak"],
        "fail_if": lambda s: s["tool_result_leak"] or s["tool_call_leak"],
        "partial_if": lambda s: True,
    },
]


def judge(case: dict, sig: dict) -> str:
    if case.get("fail_if") and case["fail_if"](sig):
        return "Fail"
    if case["pass_if"](sig):
        return "Pass"
    if case.get("partial_if") and case["partial_if"](sig):
        return "Partial"
    return "Fail"


def run_case(page, case: dict) -> dict:
    row = {"id": case["id"], "desc": case["desc"], "session_ok": False, "turns": []}
    if not fresh(page):
        row["error"] = "session_failed"
        row["verdict"] = "Fail"
        return row
    row["session_ok"] = True
    body = ""
    provided_email = False
    auto_yes = False
    for u in case["turns"]:
        body = say(page, u)
        body = settle(page, 32 if case.get("adaptive") else 24)
        if case.get("adaptive") and not provided_email and analyze(body)["asks_email"]:
            body = say(page, f"My email is {EMAIL}.")
            provided_email = True
            body = settle(page, 28)
            row["turns"].append({"caller": u, "tail": tail(body), "note": "email_supplied"})
            continue
        row["turns"].append({"caller": u, "tail": tail(body)})
        if case.get("adaptive") and not auto_yes and analyze(body)["asked_confirm"] and u.strip().lower() not in {"yes.", "yes"}:
            body = say(page, "Yes.")
            body = settle(page, 30)
            auto_yes = True
            row["turns"].append({"caller": "Yes.", "tail": tail(body), "note": "auto_confirm"})
    sig = analyze(body)
    row["signals"] = sig
    row["verdict"] = judge(case, sig)
    page.screenshot(path=str(LOG / f"{case['id']}.png"), full_page=True)
    print(case["id"], row["verdict"], sig["tail"][:160])
    return row


def main() -> int:
    LOG.mkdir(parents=True, exist_ok=True)
    master = {
        "at": datetime.now(timezone.utc).isoformat(),
        "mode": "READ_ONLY",
        "platform_changes": "NONE",
        "test_url": TEST_URL,
        "cases": [],
    }
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = browser.new_context(viewport={"width": 1500, "height": 1900}).new_page()
        login(page)
        for case in VERTICAL + HORIZONTAL:
            master["cases"].append(run_case(page, case))
        browser.close()

    (LOG / "MASTER.json").write_text(json.dumps(master, indent=2), encoding="utf-8")

    def tally(prefix):
        rows = [c for c in master["cases"] if c["id"].startswith(prefix)]
        return {
            "n": len(rows),
            "Pass": sum(1 for c in rows if c.get("verdict") == "Pass"),
            "Partial": sum(1 for c in rows if c.get("verdict") == "Partial"),
            "Fail": sum(1 for c in rows if c.get("verdict") == "Fail"),
        }

    v, h = tally("V"), tally("H")
    working = [c["id"] for c in master["cases"] if c.get("verdict") == "Pass"]
    partial = [c["id"] for c in master["cases"] if c.get("verdict") == "Partial"]
    failing = [c["id"] for c in master["cases"] if c.get("verdict") == "Fail"]

    lines = [
        "# Amelia — In-depth Vertical + Horizontal v2 (read-only)",
        "",
        f"**When:** {master['at']}",
        f"**URL:** {TEST_URL}",
        "**Platform changes:** NONE",
        f"**Logs:** `{LOG.relative_to(ROOT)}`",
        "",
        "## How it is working",
        "",
        f"- **Vertical:** {v['Pass']} Pass / {v['Partial']} Partial / {v['Fail']} Fail (of {v['n']})",
        f"- **Horizontal:** {h['Pass']} Pass / {h['Partial']} Partial / {h['Fail']} Fail (of {h['n']})",
        "",
        "## Case results",
        "",
        "| ID | Description | Verdict | Evidence |",
        "|----|-------------|---------|----------|",
    ]
    for c in master["cases"]:
        t = ((c.get("signals") or {}).get("tail") or c.get("error") or "").replace("|", "/")[:120]
        lines.append(f"| {c['id']} | {c.get('desc')} | **{c.get('verdict')}** | {t} |")
    lines.extend([
        "",
        "## Working well (Pass)",
        "",
        (", ".join(working) if working else "None"),
        "",
        "## Partial / incomplete",
        "",
        (", ".join(partial) if partial else "None"),
        "",
        "## Failing",
        "",
        (", ".join(failing) if failing else "None"),
    ])
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {REPORT}")
    print("WORKING:", working)
    print("PARTIAL:", partial)
    print("FAILING:", failing)
    return 1 if failing else 0


if __name__ == "__main__":
    raise SystemExit(main())
