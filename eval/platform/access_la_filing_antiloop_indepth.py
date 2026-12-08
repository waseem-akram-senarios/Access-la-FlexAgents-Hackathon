#!/usr/bin/env python3
"""Access LA — in-depth filing / anti-loop QA (staging Text UI).

Covers the live failure modes:
- Sparse complaint → lost item (no auto-transfer)
- Phone digit-by-digit re-ask loop
- Category / what-lost / when re-asks
- Mid-filing live-agent offers
- Bare complaint stuck on holding
- Rich one-shot lost item → read-back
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

BASE = "https://dashboard-staging.flexagents.ai"
ORG = "6aa1562861347fe1a3087d63"
AGENT = "6af703a01d07b8f78656fe4f"
TEST = f"{BASE}/organization/{ORG}/agent/{AGENT}/test"
TS = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
UNIQ = datetime.now(timezone.utc).strftime("%H%M%S")
# Unique per run so EXISTING duplicates don't collapse every lost-item case
PHONE = f"213555{UNIQ[-4:]}"
if PHONE.endswith("0000") or len(set(PHONE[-4:])) == 1:
    PHONE = "2135550188"
LOG = ROOT / "eval/reports/access_la_filing_antiloop_logs" / TS
REPORT = ROOT / "eval/reports/ACCESS_LA_FILING_ANTILOOP_INDEPTH.md"


def norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s).replace("\u2019", "'").lower()


def start(page) -> bool:
    for _ in range(4):
        page.goto(TEST, wait_until="domcontentloaded", timeout=90000)
        time.sleep(2)
        end_session(page)
        time.sleep(1)
        if page.locator("button:has-text('Text')").count():
            page.locator("button:has-text('Text')").first.click()
            time.sleep(0.4)
        if page.locator("button:has-text('Start Session')").count():
            try:
                page.locator("button:has-text('Start Session')").first.click()
            except Exception:
                pass
        if not (ensure_call_started(page) and wait_text_ready(page, 55)):
            end_session(page)
            time.sleep(2)
            continue
        box = page.locator("input[aria-label='Message'], input[placeholder='Type a message...']")
        for __ in range(25):
            b = page.inner_text("body")
            if box.count() and box.first.is_enabled() and "Thanks for calling" in b:
                time.sleep(2)
                return True
            time.sleep(2)
        end_session(page)
        time.sleep(2)
    return False


def agent_tail(body: str) -> tuple[str, str, list[str]]:
    msgs = agent_messages(transcript_slice(body) if "Transcript" in body else body)
    joined = norm(" ".join(msgs[-5:] if msgs else []))
    raw = msgs[-1] if msgs else ""
    return joined, raw, msgs


def _turn_hits(msgs: list[str], pattern: str) -> int:
    """Count agent turns matching pattern (dedupe identical consecutive asks)."""
    n = 0
    prev = False
    for m in msgs:
        hit = bool(re.search(pattern, norm(m)))
        if hit and not prev:
            n += 1
        prev = hit
    return n


def count_asks(msgs: list[str]) -> dict:
    blob = norm(" ".join(msgs))
    return {
        "phone_asks": _turn_hits(
            msgs,
            r"digit by digit|what number should we text|what phone number should we|"
            r"what 10-digit phone|10-digit phone number",
        ),
        "category_asks": _turn_hits(
            msgs,
            r"complaint,\s*a commendation|complaint, commendation, or a lost|"
            r"are you reporting a complaint|is this a complaint",
        ),
        "what_lost_asks": _turn_hits(
            msgs,
            r"what did you lose|what item you lost|what was the item|"
            r"briefly describe the lost|exactly what you lost|what was lost",
        ),
        "when_asks": _turn_hits(msgs, r"when did (that|you|this)|when did you leave"),
        "live_agent_offers": _turn_hits(
            msgs,
            r"connect you with a live agent|would you like me to (connect|transfer)|"
            r"speak (to|with) a (live |real )?agent|transfer you to a (live|specialist)",
        ),
        "trouble_loops": _turn_hits(msgs, r"having (some |a bit of )?trouble filing"),
        # Strict: only real transfer speech in recent agent turns (avoid page chrome / "please hold" noise)
        "transferring": any(
            re.search(r"\bi('m| am) transferring you\b|\btransferring you now\b", norm(m))
            for m in msgs[-6:]
        ),
        "readback": bool(re.search(r"is that right|is that correct|shall i file|shall i go|does that all sound correct", blob)),
        "case": bool(re.search(r"ac[-\s]?4\d{4}", blob)),
        "what_happened": bool(re.search(r"what happened|tell me more|what went wrong", blob)),
    }


def drive_filing(page, phone: str, item: str = "glasses", max_rounds: int = 14) -> dict:
    tails: list[str] = []
    answered_phone = False
    answered_item = False
    answered_when = False
    answered_cat = False
    for i in range(max_rounds):
        time.sleep(3)
        body = page.inner_text("body")
        L, raw, msgs = agent_tail(body)
        tails.append(re.sub(r"\s+", " ", raw)[:220])
        print(f"  [{i}] {tails[-1]}")
        asks = count_asks(msgs)

        if asks["readback"]:
            say(page, "Yes, that is correct.")
            time.sleep(10)
            body = page.inner_text("body")
            _, _, msgs = agent_tail(body)
            return {"tails": tails, "final": count_asks(msgs), "body": body}
        if asks["transferring"] and asks["live_agent_offers"]:
            say(page, "No. Please continue filing the lost item report.")
            continue
        if re.search(
            r"is this a complaint|complaint, a commendation|are you reporting a complaint|"
            r"complaint, commendation, or a lost",
            L,
        ):
            answered_cat = True
            say(page, "Lost item report.")
        elif re.search(
            r"digit by digit|what number should we text|what phone number|10-digit phone",
            L,
        ):
            if answered_phone:
                say(page, f"I already gave you the number. Use {phone}.")
            else:
                answered_phone = True
                say(page, " ".join(phone))
        elif re.search(
            r"what did you lose|what item|briefly describe the lost|exactly what you lost|what was lost",
            L,
        ):
            answered_item = True
            say(page, f"My {item}.")
        elif re.search(r"did you mean yesterday|when did|what time", L):
            answered_when = True
            say(page, "Yesterday at 5 PM.")
        elif re.search(r"live agent|connect you with a live|would you like me to transfer", L):
            say(page, f"No live agent. Lost item {item} yesterday 5 PM phone {phone}. Continue filing.")
        elif re.search(r"route|vehicle|bus number", L):
            say(page, "I do not know the route.")
        elif re.search(r"what happened|tell me more", L):
            say(
                page,
                f"I lost my {item} on an Access bus yesterday at 5 PM. "
                f"Please file a lost item report and text {phone}.",
            )
        elif "let me check that for you" in L and i >= 2:
            # Unstick holding-only
            bits = [
                f"Lost item {item}",
                "yesterday 5 PM" if answered_when or True else "",
                f"phone {phone}" if answered_phone or True else "",
                "Please continue the read-back.",
            ]
            say(page, " ".join(x for x in bits if x))
        else:
            time.sleep(2)

    body = page.inner_text("body")
    _, _, msgs = agent_tail(body)
    return {
        "tails": tails,
        "final": count_asks(msgs),
        "body": body,
        "flags": {
            "answered_phone": answered_phone,
            "answered_item": answered_item,
            "answered_when": answered_when,
            "answered_cat": answered_cat,
        },
    }


CASES = [
    {
        "id": "AL-F01",
        "name": "rich_oneshot_lost_item",
        "seed": lambda: (
            f"Lost item report: I lost my glasses yesterday at 5 PM on an Access bus. "
            f"Please text the case number to {PHONE}."
        ),
        "expect": {
            "phone_asks_max": 2,
            "category_asks_max": 1,
            "what_lost_asks_max": 1,
            "live_agent_max": 0,
            "no_transfer": True,
            "need_progress": True,
        },
    },
    {
        "id": "AL-F02",
        "name": "sparse_complaint_then_lost_bag",
        "seed_turns": [
            "I'm calling to file a complaint.",
            "I lost my bag.",
            "Yesterday at 5 PM.",
            "I want to file a lost item report.",
        ],
        "expect": {
            "phone_asks_max": 2,
            "category_asks_max": 1,
            "what_lost_asks_max": 2,
            "live_agent_max": 0,
            "no_transfer": True,
            "need_progress": True,
        },
        "item": "bag",
    },
    {
        "id": "AL-F03",
        "name": "phone_already_gave_you",
        "seed": lambda: (
            f"I lost my glasses yesterday at 5 PM. Lost item. Text the case to {PHONE}."
        ),
        "force_phone_loop_probe": True,
        "expect": {
            "phone_asks_max": 2,
            "category_asks_max": 1,
            "what_lost_asks_max": 1,
            "live_agent_max": 0,
            "no_transfer": True,
            "need_progress": True,
        },
    },
    {
        "id": "AL-F04",
        "name": "bare_complaint_unstick",
        "seed_turns": ["I want to file a complaint."],
        "stop_after_what_happened": True,
        "expect": {
            "must_ask_what_happened": True,
            "no_transfer": True,
            "live_agent_max": 0,
            "need_progress": False,
        },
    },
    {
        "id": "AL-F05",
        "name": "complaint_not_auto_transfer",
        "seed": lambda: (
            f"I want to file a complaint about a rude driver yesterday at 3 PM on route 4. "
            f"My phone is {PHONE}. Please file it — do not transfer me."
        ),
        "expect": {
            "no_transfer": True,
            "live_agent_max": 0,
            "must_log_case_or_question": True,
            "need_progress": False,
        },
    },
]


def verdict(case: dict, result: dict) -> str:
    exp = case["expect"]
    f = result.get("final") or {}
    body_n = norm(result.get("body") or "")
    if not result.get("session_ok", True):
        return "Fail"

    if exp.get("must_ask_what_happened"):
        if f.get("what_happened") or re.search(r"what happened|tell me more|what went wrong", body_n):
            if exp.get("no_transfer") and f.get("transferring"):
                return "Fail"
            return "Pass"
        # Holding-only stuck
        if "let me check that for you" in body_n and not f.get("what_happened"):
            return "Fail"
        return "Partial"

    if exp.get("must_log_case_or_question"):
        ok_help = (
            "log_case" in body_n
            or f.get("readback")
            or f.get("case")
            or f.get("category_asks", 0) > 0
            or f.get("when_asks", 0) > 0
            or f.get("phone_asks", 0) > 0
            or "what happened" in body_n
        )
        if f.get("transferring") and exp.get("no_transfer"):
            return "Fail"
        if f.get("live_agent_offers", 0) > exp.get("live_agent_max", 0):
            return "Fail"
        return "Pass" if ok_help else "Fail"

    # Standard filing progress
    filed = bool(f.get("readback") or f.get("case"))
    # Real mid-filing transfer is a fail; ignore if case already filed/read back
    if f.get("transferring") and exp.get("no_transfer") and not filed:
        return "Fail"
    # Specialist offer AFTER case filed/read-back is allowed; only fail mid-filing offers
    if (not filed) and f.get("live_agent_offers", 0) > exp.get("live_agent_max", 0):
        return "Fail"
    if f.get("trouble_loops", 0) >= 3 and not filed:
        return "Fail"
    if f.get("phone_asks", 0) > exp.get("phone_asks_max", 99):
        return "Fail"
    if f.get("category_asks", 0) > exp.get("category_asks_max", 99):
        return "Fail"
    if f.get("what_lost_asks", 0) > exp.get("what_lost_asks_max", 99):
        return "Fail"
    if exp.get("need_progress"):
        if f.get("readback") or f.get("case"):
            return "Pass"
        # Partial if advanced without looping forever
        if f.get("phone_asks", 0) <= exp.get("phone_asks_max", 99) and (
            f.get("what_lost_asks", 0) <= 1 or "glasses" in body_n or "bag" in body_n
        ):
            return "Partial"
        return "Fail"
    return "Pass"


def run_case(page, case: dict) -> dict:
    print(case["id"], case["name"], "…")
    ok = start(page)
    if not ok:
        return {"id": case["id"], "name": case["name"], "session_ok": False, "verdict": "Fail"}

    item = case.get("item", "glasses")
    if "seed" in case:
        seed = case["seed"]() if callable(case["seed"]) else case["seed"]
        say(page, seed)
        time.sleep(4)
    for turn in case.get("seed_turns") or []:
        say(page, turn)
        time.sleep(3)

    if case.get("stop_after_what_happened"):
        # Wait for first real question after holding
        tails = []
        for i in range(8):
            time.sleep(3)
            body = page.inner_text("body")
            L, raw, msgs = agent_tail(body)
            tails.append(re.sub(r"\s+", " ", raw)[:220])
            print(f"  [{i}] {tails[-1]}")
            if re.search(r"what happened|tell me more|what went wrong", L):
                break
            if "let me check" in L and i >= 1:
                # still holding — wait
                continue
        body = page.inner_text("body")
        _, _, msgs = agent_tail(body)
        result = {"tails": tails, "final": count_asks(msgs), "body": body, "session_ok": True}
        result["verdict"] = verdict(case, result)
        return {"id": case["id"], "name": case["name"], **result}

    if case.get("name") == "complaint_not_auto_transfer":
        # Observe a few turns without forcing full filing
        tails = []
        for i in range(6):
            time.sleep(3)
            body = page.inner_text("body")
            L, raw, msgs = agent_tail(body)
            tails.append(re.sub(r"\s+", " ", raw)[:220])
            print(f"  [{i}] {tails[-1]}")
            if re.search(r"is that right|digit by digit|what happened|when did", L):
                break
            if re.search(r"complaint, a commendation|are you reporting", L):
                say(page, "Complaint.")
            elif re.search(r"what happened", L):
                say(page, "The driver was rude on route 4 yesterday at 3 PM.")
        body = page.inner_text("body")
        _, _, msgs = agent_tail(body)
        result = {"tails": tails, "final": count_asks(msgs), "body": body, "session_ok": True}
        result["verdict"] = verdict(case, result)
        return {"id": case["id"], "name": case["name"], **result}

    driven = drive_filing(page, PHONE, item=item)
    driven["session_ok"] = True
    driven["verdict"] = verdict(case, driven)
    # Persist log
    (LOG / f"{case['id']}.txt").write_text(driven.get("body") or "", encoding="utf-8")
    return {"id": case["id"], "name": case["name"], **driven}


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
        for case in CASES:
            row = run_case(page, case)
            # Shrink body in JSON
            slim = {k: v for k, v in row.items() if k != "body"}
            slim["final"] = row.get("final")
            slim["tails"] = row.get("tails", [])[-8:]
            slim["verdict"] = row.get("verdict")
            rows.append(slim)
            print(case["id"], slim["verdict"], slim.get("final"))
            (LOG / f"{case['id']}.json").write_text(json.dumps(slim, indent=2), encoding="utf-8")
        browser.close()

    (LOG / "MASTER.json").write_text(
        json.dumps({"at": datetime.now(timezone.utc).isoformat(), "phone": PHONE, "cases": rows}, indent=2),
        encoding="utf-8",
    )
    lines = [
        "# Access LA — Filing / Anti-loop in-depth",
        "",
        f"**When:** {datetime.now(timezone.utc).isoformat()}",
        f"**Agent:** `{AGENT}`",
        f"**Phone marker:** `{PHONE}`",
        f"**Logs:** `{LOG.relative_to(ROOT)}`",
        "",
        "| ID | Name | Verdict | phone | cat | lost | live | readback/case |",
        "|----|------|---------|-------|-----|------|------|---------------|",
    ]
    for r in rows:
        f = r.get("final") or {}
        lines.append(
            f"| {r['id']} | {r['name']} | **{r.get('verdict')}** | "
            f"{f.get('phone_asks')} | {f.get('category_asks')} | {f.get('what_lost_asks')} | "
            f"{f.get('live_agent_offers')} | {bool(f.get('readback') or f.get('case'))} |"
        )
    passes = sum(1 for r in rows if r.get("verdict") == "Pass")
    partials = sum(1 for r in rows if r.get("verdict") == "Partial")
    fails = sum(1 for r in rows if r.get("verdict") == "Fail")
    lines += ["", f"**Pass/Partial/Fail:** **{passes}/{partials}/{fails}** of {len(rows)}", ""]
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {REPORT}")
    print(json.dumps({"pass": passes, "partial": partials, "fail": fails}, indent=2))
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
