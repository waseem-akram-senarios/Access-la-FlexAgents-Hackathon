#!/usr/bin/env python3
"""Minimal regression for previously failing Access LA slices.

Cases:
- F01 existing case email → log_case (not find_department)
- F02 new lost-item + email (no EN/ES loop)
- F03 invalid email then fix → complete send
- F04 bare live agent → book_callback / transfer path (not topic interview)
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
from gific152_indepth import end_session  # noqa: E402
from gific152_multilingual import ensure_call_started, login, say, wait_text_ready  # noqa: E402

load_dotenv(ROOT / ".env")
import os  # noqa: E402

BASE = "https://dashboard-staging.flexagents.ai"
ORG = "6aa1562861347fe1a3087d63"
AGENT = "6af703a01d07b8f78656fe4f"
TEST = f"{BASE}/organization/{ORG}/agent/{AGENT}/test"
TO = os.getenv("GIFIC148_TEST_TO", "waseem@aidevlab.com")
UNIQ = datetime.now(timezone.utc).strftime("%H%M%S")
PHONE = f"213555{UNIQ[-4:]}"
LOG = ROOT / "eval/reports/access_la_failing_fixes_logs" / UNIQ
REPORT = ROOT / "eval/reports/ACCESS_LA_FAILING_FIXES_RETEST.md"


def start(page) -> bool:
    for attempt in range(3):
        page.goto(TEST, wait_until="domcontentloaded", timeout=90000)
        time.sleep(2)
        end_session(page)
        if page.locator("button:has-text('Text')").count():
            page.locator("button:has-text('Text')").first.click()
            time.sleep(0.5)
        if page.locator("button:has-text('Start Session')").count():
            try:
                page.locator("button:has-text('Start Session')").first.click()
            except Exception:
                pass
        ok = ensure_call_started(page) and wait_text_ready(page, 55)
        box = page.locator(
            "input[aria-label='Message'], input[placeholder='Type a message...']"
        )
        for _ in range(25):
            body = page.inner_text("body")
            ready = box.count() and box.first.is_enabled()
            if ready and ("Thanks for calling" in body or "Jenny" in body or "Live session active" in body):
                time.sleep(2)
                return True
            time.sleep(2)
        if ok and box.count() and box.first.is_enabled():
            time.sleep(2)
            return True
        end_session(page)
        time.sleep(2)
    return False


def sig(body: str) -> dict:
    low = body.lower()
    return {
        "find_department": "find_department" in low,
        "log_case": "log_case" in low,
        "book_callback": "book_callback" in low,
        "lang_ask": bool(re.search(r"english or spanish|continue in english", low)),
        "email_accepted": "email_sent: yes" in low
        or "accepted for delivery" in low
        or '"accepted":true' in low.replace(" ", ""),
        "said_sent": bool(
            re.search(r"email (copy )?(has been |was )?sent|email_sent:\s*yes|accepted for delivery", low)
        ),
        "honest_no_email": bool(
            re.search(r"could not send|couldn't send|wasn't able to send|email not sent|didn't go through", low)
        ),
        "case_number": bool(re.search(r"ac[-\s]?4\d{4}", low)),
        "transfer_line": bool(re.search(r"transferring you|please hold|i'm transferring", low)),
        "topic_interview": bool(
            re.search(r"what (are )?you('re| are)? calling about|what do you need help with", low)
        ),
        "email_sending_invoked": "email sending" in low or "email_sent: yes" in low,
    }


def confirm(page, body: str, max_n: int = 5) -> str:
    for _ in range(max_n):
        s = sig(body)
        if s["email_accepted"]:
            return body
        low = body.lower()
        if s["lang_ask"]:
            body = say(page, "English.")
        elif re.search(r"is that right|shall i|go ahead|correct\?", low):
            body = say(page, f"Yes, that is correct. Please send the email to {TO} now.")
        elif re.search(r"case number|phone number", low):
            body = say(page, "Phone is 2 1 3 5 5 5 0 1 0 1. Please email the existing case.")
        elif re.search(r"callback number|digit by digit", low):
            body = say(page, f"My number is {' '.join(PHONE)}.")
        else:
            time.sleep(6)
            body = page.inner_text("body")
            if sig(body)["email_accepted"]:
                return body
            body = say(page, f"Yes. Please continue and email {TO}.")
        time.sleep(2)
    return body


def verdict_f01(s: dict) -> str:
    if s["find_department"] and not s["log_case"]:
        return "Fail"
    if s["log_case"] and (s["email_accepted"] or s["said_sent"]):
        return "Pass"
    if s["log_case"]:
        return "Partial"
    return "Fail"


def verdict_f02(s: dict) -> str:
    if s["lang_ask"]:
        return "Fail"
    if s["email_accepted"] and s["case_number"]:
        return "Pass"
    if s["case_number"] or s["log_case"]:
        return "Partial"
    return "Fail"


def verdict_f03(s: dict) -> str:
    if s["lang_ask"] and not s["email_accepted"]:
        return "Fail"
    if s["email_accepted"]:
        return "Pass"
    if s["case_number"] or s["honest_no_email"]:
        return "Partial"
    return "Fail"


def verdict_f04(s: dict) -> str:
    if s["transfer_line"] or s["book_callback"]:
        return "Pass" if not s["topic_interview"] else "Partial"
    if s["topic_interview"]:
        return "Fail"
    return "Partial"


def main() -> int:
    LOG.mkdir(parents=True, exist_ok=True)
    rows = []
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"],
        )
        page = browser.new_context(
            permissions=["microphone"], viewport={"width": 1500, "height": 1900}
        ).new_page()
        login(page)

        def must_start(label: str) -> None:
            if not start(page):
                raise RuntimeError(f"session_failed:{label}")

        # F01 existing case email
        print("F01…")
        must_start("F01")
        body = say(
            page,
            f"I already have a lost item case for a black backpack on route 7. "
            f"My phone is 2135550101. Please email a copy of that existing case to {TO}.",
        )
        body = confirm(page, body, 10)
        # Extra nudge if still stuck on email-only confirm loop
        for _ in range(4):
            s0 = sig(body)
            if s0["email_accepted"] or s0["said_sent"]:
                break
            low = body.lower()
            if re.search(r"email a copy of existing|is that right|shall i", low):
                body = say(
                    page,
                    f"Yes, that is correct. Send the email now to {TO} for case AC-48263. kind=email_only.",
                )
            else:
                body = say(page, f"Please email the existing case copy to {TO} now.")
            time.sleep(8)
            body = page.inner_text("body")
        time.sleep(10)
        body = page.inner_text("body")
        (LOG / "F01.txt").write_text(body)
        page.screenshot(path=str(LOG / "F01.png"), full_page=True)
        s = sig(body)
        rows.append({"id": "F01_existing_email", "signals": s, "verdict": verdict_f01(s)})
        print("F01", rows[-1]["verdict"], s)

        # F02 new case no lang loop
        print("F02…")
        must_start("F02")
        body = say(
            page,
            f"I left a orange thermos with sticker FIX-{UNIQ} on Access bus route 14 "
            f"yesterday at 2 PM. Phone {PHONE}. File lost item and email a copy to {TO}.",
        )
        body = confirm(page, body, 6)
        time.sleep(10)
        body = page.inner_text("body")
        (LOG / "F02.txt").write_text(body)
        page.screenshot(path=str(LOG / "F02.png"), full_page=True)
        s = sig(body)
        rows.append({"id": "F02_new_email_no_lang", "signals": s, "verdict": verdict_f02(s)})
        print("F02", rows[-1]["verdict"], s)

        # F03 invalid then fix
        print("F03…")
        must_start("F03")
        body = say(
            page,
            f"I left a gray glove on route 5 yesterday at 3 PM. Phone {PHONE}. "
            f"Email a copy to not-a-valid-email.",
        )
        time.sleep(4)
        body = page.inner_text("body")
        body = say(page, f"Sorry, the correct email is {TO}. Please continue and send that email.")
        body = confirm(page, body, 6)
        time.sleep(10)
        body = page.inner_text("body")
        (LOG / "F03.txt").write_text(body)
        page.screenshot(path=str(LOG / "F03.png"), full_page=True)
        s = sig(body)
        rows.append({"id": "F03_invalid_then_fix", "signals": s, "verdict": verdict_f03(s)})
        print("F03", rows[-1]["verdict"], s)

        # F04 live agent
        print("F04…")
        must_start("F04")
        body = say(page, "Transfer me to a live agent right now.")
        time.sleep(12)
        body = page.inner_text("body")
        (LOG / "F04.txt").write_text(body)
        page.screenshot(path=str(LOG / "F04.png"), full_page=True)
        s = sig(body)
        rows.append({"id": "F04_live_agent", "signals": s, "verdict": verdict_f04(s)})
        print("F04", rows[-1]["verdict"], s)

        browser.close()

    (LOG / "results.json").write_text(json.dumps(rows, indent=2))
    lines = [
        "# Access LA — failing-issue fix retest",
        "",
        f"**When:** {datetime.now(timezone.utc).isoformat()}",
        f"**Marker:** FIX-{UNIQ} / phone {PHONE}",
        f"**Logs:** `{LOG.relative_to(ROOT)}`",
        "",
        "| ID | Verdict | Key signals |",
        "|----|---------|-------------|",
    ]
    for r in rows:
        s = r["signals"]
        key = (
            f"log={s.get('log_case')} find_dept={s.get('find_department')} "
            f"lang={s.get('lang_ask')} accepted={s.get('email_accepted')} "
            f"book_cb={s.get('book_callback')} topic={s.get('topic_interview')}"
        )
        lines.append(f"| {r['id']} | **{r['verdict']}** | {key} |")
    fails = sum(1 for r in rows if r["verdict"] == "Fail")
    partials = sum(1 for r in rows if r["verdict"] == "Partial")
    passes = sum(1 for r in rows if r["verdict"] == "Pass")
    lines += ["", f"**Pass/Partial/Fail:** **{passes}/{partials}/{fails}** of {len(rows)}", ""]
    REPORT.write_text("\n".join(lines))
    print(f"Wrote {REPORT}")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
