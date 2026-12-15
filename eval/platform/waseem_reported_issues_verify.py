#!/usr/bin/env python3
"""
Verify every reported handoff issue is solved on Waseem BFT PlatformTesting ONLY.
Does not modify Sheldon.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

API = "https://api-staging.flexagents.ai"
BASE = "https://dashboard-staging.flexagents.ai"
ORG = "6aa1562861347fe1a3087d63"
AGENT = "6b1fce8674b0bce8aa95d76c"  # Waseem BFT PlatformTesting
USER = os.environ["FLEXAGENTS_USERNAME"]
PW = os.environ["FLEXAGENTS_PASSWORD"]
OUT = ROOT / "eval/reports/waseem_reported_issues_verify"
EV = OUT / "evidence"
OUT.mkdir(parents=True, exist_ok=True)
EV.mkdir(parents=True, exist_ok=True)

# Cases mapped to the reported write-ups (UTA geography on this agent)
CASES = [
    {
        "id": "manas_walmart_kb_on_path",
        "prompt": "I want to go from 250 S 900 E, Salt Lake City, to the nearest Walmart. Leave now.",
        "maps_to": "Manas/Sheldon KB-on success path; KB-off combined-q failure",
    },
    {
        "id": "call1_downtown_college_mall",
        "prompt": "How do I get from the Downtown Transit Center to College Mall by 5 PM?",
        "maps_to": "Call 1 — only one place searched / College Mall lost",
    },
    {
        "id": "two_places_biology_style",
        "prompt": "I want to go from University of Utah to 3315 E Longview Avenue, Salt Lake City. Leave now.",
        "maps_to": "Hand-off gap — two places, one box (Biology→Longview style)",
    },
]


def api_login() -> str:
    req = urllib.request.Request(
        API + "/v1/auth/login",
        data=json.dumps({"email": USER, "password": PW}).encode(),
        headers={"content-type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())["accessToken"]


def api_post(tok: str, path: str, payload: dict):
    req = urllib.request.Request(
        API + path,
        data=json.dumps(payload).encode(),
        headers={"content-type": "application/json", "authorization": f"Bearer {tok}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        body = e.read().decode() if hasattr(e, "read") else str(e)
        try:
            return json.loads(body)
        except Exception:
            return {"error": body[:2000]}


def body(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def hard_login(page) -> None:
    for attempt in range(8):
        try:
            page.goto(f"{BASE}/login", wait_until="domcontentloaded", timeout=90000)
            for _ in range(30):
                if page.locator("#email").count() or page.locator('input[type="email"]').count():
                    break
                if "/organization" in (page.url or "") and "/login" not in (page.url or ""):
                    return
                time.sleep(1)
            if page.locator("#email").count():
                page.fill("#email", USER)
                page.fill("#password", PW)
            else:
                page.fill('input[type="email"]', USER)
                page.fill('input[type="password"]', PW)
            page.click('button[type="submit"], button:has-text("Sign In")')
            for _ in range(50):
                b = body(page)
                url = page.url or ""
                if "Organizations you can access" in b or "All organizations" in b:
                    return
                if "/organization" in url and "/login" not in url:
                    return
                time.sleep(1)
        except Exception as e:
            print("[login]", attempt + 1, e, flush=True)
        time.sleep(3)
    raise RuntimeError("login failed")


def analyze_reported_issues(events: list, prompt: str) -> dict:
    """Score each reported issue as SOLVED / OPEN / PARTIAL."""
    has_query_schema = None
    trip_handoffs = []
    all_handoffs = []
    geocode_qs = []
    stop_qs = []
    tools = []
    results = []
    speeches = []
    hold = 0

    for e in events:
        kind = e.get("kind")
        p = e.get("payload") or {}
        if kind == "call_start":
            for d in p.get("subagentDefinitions") or []:
                if "trip" in (d.get("name") or "").lower():
                    inputs = [i.get("name") for i in (d.get("inputs") or [])]
                    has_query_schema = "query" in inputs
        if kind == "handoff":
            tool = p.get("tool") or ""
            args = {k: v for k, v in (p.get("args") or {}).items() if v not in (None, "")}
            all_handoffs.append({"tool": tool, "args": args})
            if "trip" in tool.lower():
                trip_handoffs.append(args)
        if kind == "dispatch_call":
            tool = p.get("toolName") or ""
            query = p.get("query") if isinstance(p.get("query"), dict) else {}
            q = query.get("q") or query.get("address") or query.get("name")
            tools.append({"tool": tool, "q": q, "status": p.get("status"), "query": query})
            if "geocode" in tool:
                geocode_qs.append(q)
            if "find_stop" in tool or "stop_by_name" in tool:
                stop_qs.append(q)
        if kind == "result":
            res = p.get("result") if isinstance(p.get("result"), dict) else {}
            results.append(
                {
                    "tool": p.get("tool"),
                    "status": res.get("status"),
                    "summary": (res.get("summary") or "")[:300],
                }
            )
        if kind == "agent_speech":
            t = str(p.get("text") or "").strip()
            if t:
                speeches.append(t)
                if re.search(r"still checking|let me check|i.?ll check|hang on", t, re.I):
                    hold += 1

    # Detect combined origin+destination stuffed into one q
    def looks_combined(q) -> bool:
        if not isinstance(q, str):
            return False
        low = q.lower()
        return bool(
            ("origin" in low and "destination" in low)
            or (re.search(r"\bfrom\b.+\bto\b", low) and len(q) > 40)
            or (";" in q and ("walmart" in low or "destination" in low))
        )

    combined_geocode = any(looks_combined(q) for q in geocode_qs)
    combined_stop = any(looks_combined(q) for q in stop_qs)
    combined_any = combined_geocode or combined_stop

    # Trip handoff used free-text query with both places
    trip_query_vals = []
    trip_tool_q_vals = []
    for args in trip_handoffs:
        for k, v in args.items():
            if not isinstance(v, str):
                continue
            if k == "query" or k.endswith("__query"):
                trip_query_vals.append(v)
            if k == "q" or k.endswith("__q") or "geocode" in k.lower():
                trip_tool_q_vals.append(v)

    full_in_query = any(
        len(v) > 25
        and (
            ("from" in v.lower() and "to" in v.lower())
            or ("walmart" in v.lower() and ("900" in v or "250" in v.lower()))
            or ("downtown" in v.lower() and "college" in v.lower())
            or ("university" in v.lower() and "longview" in v.lower())
        )
        for v in trip_query_vals
    )
    # sticky: same non-empty q appears on 2+ different geocode calls with different intended places
    sticky = False
    if len(geocode_qs) >= 2 and len(set(x for x in geocode_qs if x)) == 1:
        # identical q reused — bad if that q looks like only one place OR combined
        sticky = True
    # also sticky if handoff tool-q present and matches later geocode overwrites
    if trip_tool_q_vals and geocode_qs:
        for hq in trip_tool_q_vals:
            if hq and sum(1 for g in geocode_qs if g == hq) >= 2:
                sticky = True

    dup_guard = any(
        r.get("status") in ("not_capable", "failed")
        and re.search(r"no results|already ran|exact call|not capable", (r.get("summary") or ""), re.I)
        for r in results
    ) or any(re.search(r"no results were found for this request", s, re.I) for s in speeches)

    plan_called = any("plan_trip" in (t.get("tool") or "") for t in tools)
    plan_ok = any("plan_trip" in (r.get("tool") or "") and r.get("status") == "success" for r in results)
    trip_handoff = bool(trip_handoffs)
    separate_geocodes = len([q for q in geocode_qs if q]) >= 2 and not combined_geocode
    workaround_multi = len(all_handoffs) >= 3 and not trip_handoff

    # Issue checklist from the write-ups
    issues = {
        "I1_free_text_query_on_trip_handoff_schema": {
            "solved": has_query_schema is True,
            "detail": f"has_query={has_query_schema}",
        },
        "I2_full_request_passed_in_query_not_tool_q": {
            "solved": trip_handoff and (full_in_query or (has_query_schema and trip_query_vals)),
            "detail": f"trip_query={trip_query_vals[:2]} tool_q={trip_tool_q_vals[:2]}",
        },
        "I3_not_stuffing_both_places_into_one_search_box": {
            "solved": not combined_any,
            "detail": f"combined_geocode={combined_geocode} combined_stop={combined_stop} geocode_qs={geocode_qs} stop_qs={stop_qs}",
        },
        "I4_trip_planner_direct_handoff_happens": {
            "solved": trip_handoff,
            "detail": f"trip_handoffs={len(trip_handoffs)} all_handoffs={[h['tool'] for h in all_handoffs]}",
        },
        "I5_no_three_handoff_workaround_required": {
            "solved": trip_handoff and not workaround_multi,
            "detail": f"handoff_count={len(all_handoffs)} hold_phrases={hold}",
        },
        "I6_no_sticky_handoff_q_overwrite": {
            "solved": not sticky,
            "detail": f"sticky={sticky} geocode_qs={geocode_qs}",
        },
        "I7_no_empty_result_duplicate_guard_trap": {
            "solved": not dup_guard,
            "detail": f"dup_guard={dup_guard}",
        },
        "I8_separate_origin_dest_lookups_or_plan_trip": {
            "solved": separate_geocodes or plan_called or plan_ok,
            "detail": f"geocode_count={len(geocode_qs)} plan_called={plan_called} plan_ok={plan_ok}",
        },
    }

    solved_n = sum(1 for v in issues.values() if v["solved"])
    return {
        "issues": issues,
        "solved_count": solved_n,
        "total_issues": len(issues),
        "all_solved": solved_n == len(issues),
        "has_query_schema": has_query_schema,
        "trip_handoff": trip_handoff,
        "handoffs": [h["tool"] for h in all_handoffs],
        "geocode_qs": geocode_qs,
        "stop_qs": stop_qs,
        "trip_query_vals": trip_query_vals,
        "tools": [t["tool"] for t in tools],
        "plan_called": plan_called,
        "plan_ok": plan_ok,
        "hold": hold,
        "final": (speeches[-1] if speeches else "")[:400],
        "outcome": "PASS" if solved_n == len(issues) else ("PARTIAL" if trip_handoff and has_query_schema else "FAIL"),
    }


def run_case(page, tok: str, known: set, case: dict) -> dict:
    case_id = case["id"]
    prompt = case["prompt"]
    print(f"\n==== {case_id}", flush=True)
    url = f"{BASE}/organization/{ORG}/agent/{AGENT}/test"
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    time.sleep(2)
    if "Welcome back" in body(page) and "Sign In" in body(page):
        hard_login(page)
        page.goto(url, wait_until="domcontentloaded", timeout=120000)
        time.sleep(2)

    for label in ["End Session", "End Call", "End"]:
        loc = page.locator(f"button:has-text('{label}')")
        if loc.count():
            try:
                if loc.first.is_visible():
                    loc.first.click(timeout=2000)
                    time.sleep(1)
            except Exception:
                pass
    for label in ["Text", "Start Session", "Start Call"]:
        loc = page.locator(f"button:has-text('{label}')")
        if loc.count():
            try:
                if loc.first.is_visible():
                    loc.first.click(timeout=3000)
                    time.sleep(1)
            except Exception:
                pass

    box = page.locator(
        "input[placeholder='Type a message...'], input[placeholder*='message' i], textarea[placeholder*='message' i]"
    )
    for _ in range(55):
        if box.count() and box.first.is_enabled():
            break
        start = page.locator("button:has-text('Start Session'), button:has-text('Start Call')")
        if start.count():
            try:
                start.first.click(timeout=2500)
            except Exception:
                pass
        time.sleep(1)
    if not (box.count() and box.first.is_enabled()):
        return {"id": case_id, "outcome": "ERROR", "issues": {}}

    tag = f"RPT{case_id[:10]}{int(time.time()) % 100000}"
    box.first.fill(f"{prompt} [{tag}]")
    page.keyboard.press("Enter")

    cid = None
    events: list = []
    for _ in range(30):
        time.sleep(2)
        convs = api_post(tok, "/v1/conversation/list", {"orgId": ORG, "agentId": AGENT}).get("conversations") or []
        for c in convs[:15]:
            if c["id"] in known:
                continue
            tr = api_post(
                tok,
                "/v1/conversation/trace/get",
                {"orgId": ORG, "agentId": AGENT, "conversationId": c["id"]},
            )
            ev = ((tr or {}).get("trace") or {}).get("events") or []
            caller = " ".join(
                str((e.get("payload") or {}).get("text") or "")
                for e in ev
                if e.get("kind") == "caller_speech"
            )
            if tag.lower() in caller.lower():
                cid = c["id"]
                events = ev
                break
        if cid:
            break

    for i in range(80):
        if not cid:
            break
        time.sleep(2)
        tr = api_post(
            tok,
            "/v1/conversation/trace/get",
            {"orgId": ORG, "agentId": AGENT, "conversationId": cid},
        )
        events = ((tr or {}).get("trace") or {}).get("events") or []
        a = analyze_reported_issues(events, prompt)
        if a["trip_handoff"] and (a["plan_called"] or a["plan_ok"] or i >= 25):
            # give a bit more time for plan_trip after handoff
            if a["plan_ok"] or i >= 35:
                break
        if i % 10 == 0:
            print(
                f"  wait {case_id} t={i*2}s trip={a['trip_handoff']} plan={a['plan_called']} solved={a['solved_count']}/{a['total_issues']}",
                flush=True,
            )

    if cid:
        known.add(cid)
    a = analyze_reported_issues(events, prompt)
    page.screenshot(path=str(EV / f"{case_id}.png"), full_page=False)
    row = {
        "id": case_id,
        "maps_to": case["maps_to"],
        "prompt": prompt,
        "sessionId": cid,
        "trace": f"{BASE}/organization/{ORG}/agent/{AGENT}/history/{cid}?view=trace" if cid else None,
        **a,
    }
    (EV / f"{case_id}.json").write_text(json.dumps(row, indent=2))
    print(
        case_id,
        a["outcome"],
        f"solved={a['solved_count']}/{a['total_issues']}",
        "handoffs=",
        a["handoffs"],
        "geocode_qs=",
        a["geocode_qs"],
        flush=True,
    )
    return row


def main() -> None:
    tok = api_login()
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-http2", "--disable-features=UseDnsHttpsSvcb"],
        )
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        hard_login(page)
        known = set()
        for c in (api_post(tok, "/v1/conversation/list", {"orgId": ORG, "agentId": AGENT}).get("conversations") or [])[:50]:
            known.add(c["id"])
        for case in CASES:
            try:
                results.append(run_case(page, tok, known, case))
            except Exception as e:
                results.append({"id": case["id"], "outcome": "ERROR", "error": str(e)[:300]})
                print("ERROR", case["id"], e, flush=True)
            (OUT / "RESULTS_partial.json").write_text(json.dumps(results, indent=2))
        browser.close()

    # Aggregate issue status across cases
    issue_ids = [
        "I1_free_text_query_on_trip_handoff_schema",
        "I2_full_request_passed_in_query_not_tool_q",
        "I3_not_stuffing_both_places_into_one_search_box",
        "I4_trip_planner_direct_handoff_happens",
        "I5_no_three_handoff_workaround_required",
        "I6_no_sticky_handoff_q_overwrite",
        "I7_no_empty_result_duplicate_guard_trap",
        "I8_separate_origin_dest_lookups_or_plan_trip",
    ]
    agg = {}
    for iid in issue_ids:
        vals = []
        for r in results:
            iss = (r.get("issues") or {}).get(iid)
            if iss:
                vals.append(iss.get("solved"))
        # solved if true in ALL successful case runs
        if not vals:
            status = "UNKNOWN"
        elif all(vals):
            status = "SOLVED"
        elif any(vals):
            status = "PARTIAL"
        else:
            status = "OPEN"
        agg[iid] = {"status": status, "true_in": sum(1 for v in vals if v), "cases": len(vals)}

    report = {
        "agent": "Waseem BFT PlatformTesting",
        "agentId": AGENT,
        "sheldon_untouched": True,
        "results": results,
        "issue_status": agg,
        "all_solved": all(v["status"] == "SOLVED" for v in agg.values()),
    }
    (OUT / "REPORT.json").write_text(json.dumps(report, indent=2))

    labels = {
        "I1_free_text_query_on_trip_handoff_schema": "Free-text `query` on Trip Planner handoff (KB/query field)",
        "I2_full_request_passed_in_query_not_tool_q": "Full trip request goes in `query`, not tool `q`",
        "I3_not_stuffing_both_places_into_one_search_box": "Not stuffing origin+destination into one search box",
        "I4_trip_planner_direct_handoff_happens": "Direct Trip Planner handoff happens",
        "I5_no_three_handoff_workaround_required": "No 3-handoff Place Lookup workaround required",
        "I6_no_sticky_handoff_q_overwrite": "No sticky handoff `q` overwrite on later lookups",
        "I7_no_empty_result_duplicate_guard_trap": "No empty-result duplicate-guard trap",
        "I8_separate_origin_dest_lookups_or_plan_trip": "Separate origin/dest lookups and/or plan_trip",
    }
    md = [
        "# Waseem BFT PlatformTesting — reported handoff issues verification",
        "",
        f"- Agent: `{AGENT}`",
        "- Sheldon: **not modified**",
        f"- All issues solved: **{report['all_solved']}**",
        "",
        "## Issue status",
    ]
    for iid, meta in agg.items():
        md.append(f"- **{meta['status']}** — {labels[iid]} (`{meta['true_in']}/{meta['cases']}` cases)")
    md += ["", "## Case runs"]
    for r in results:
        md.append(
            f"### {r.get('id')} — {r.get('outcome')} ({r.get('solved_count', '?')}/{r.get('total_issues', '?')})"
        )
        md.append(f"- Maps to: {r.get('maps_to')}")
        md.append(f"- Prompt: {r.get('prompt')}")
        md.append(f"- Session: `{r.get('sessionId')}`")
        if r.get("trace"):
            md.append(f"- Trace: {r['trace']}")
        md.append(f"- Handoffs: {r.get('handoffs')}")
        md.append(f"- Trip query vals: {r.get('trip_query_vals')}")
        md.append(f"- Geocode qs: {r.get('geocode_qs')}")
        md.append(f"- Final: {(r.get('final') or '')[:240]}")
        md.append("")
    (OUT / "REPORT.md").write_text("\n".join(md))
    print("\n".join(md), flush=True)
    print("Wrote", OUT, flush=True)


if __name__ == "__main__":
    main()
