#!/usr/bin/env python3
"""Compare Sheldon vs Waseem BFT PlatformTesting on the same handoff cases."""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gific214_playwright_live import staging_login, BASE  # noqa: E402

API = "https://api-staging.flexagents.ai"
ORG = "6aa1562861347fe1a3087d63"
AGENTS = {
    "Sheldon": "6b1973de19252fbfb3b6ea50",
    "Waseem_BFT_PlatformTesting": "6b1fce8674b0bce8aa95d76c",
}
USER = os.environ["FLEXAGENTS_USERNAME"]
PW = os.environ["FLEXAGENTS_PASSWORD"]
OUT = ROOT / "eval/reports/sheldon_vs_waseem_replica"
EV = OUT / "evidence"
OUT.mkdir(parents=True, exist_ok=True)
EV.mkdir(parents=True, exist_ok=True)

CASES = [
    (
        "two_places_arrive_by",
        "How do I get from Downtown Transit Center to College Mall by 5 PM?",
        "Classic Sheldon arrive-by two places",
    ),
    (
        "address_to_nearest_walmart",
        "I want to go from 250 South 900 East to the nearest Walmart. Leave now.",
        "Classic Sheldon address to nearest Walmart",
    ),
    (
        "two_places_leave_now",
        "How can I travel from University of Utah to Downtown Transit Center leaving now?",
        "Two named places leave-now",
    ),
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


def analyze(events: list) -> dict:
    out = {
        "has_query": None,
        "trip_inputs": [],
        "trip_subagent": None,
        "handoffs": [],
        "speeches": [],
        "results": [],
        "issues": [],
        "caller": [],
        "hold_count": 0,
        "tools": [],
    }
    for e in events:
        kind = e.get("kind")
        p = e.get("payload") or {}
        if kind == "call_start":
            for d in p.get("subagentDefinitions") or []:
                if "trip" in (d.get("name") or "").lower():
                    inputs = [i.get("name") for i in (d.get("inputs") or [])]
                    out["trip_inputs"] = inputs
                    out["has_query"] = "query" in inputs
                    out["trip_subagent"] = d.get("name")
        if kind == "caller_speech":
            t = p.get("text") or p.get("transcript") or ""
            if t:
                out["caller"].append(str(t)[:260])
        if kind == "handoff":
            args = {k: v for k, v in (p.get("args") or {}).items() if v not in (None, "")}
            tool = p.get("tool") or ""
            out["handoffs"].append({"tool": tool, "args": args})
            qvals = [v for k, v in args.items() if isinstance(v, str) and ("__q" in k or k == "q")]
            if len(set(qvals)) >= 2:
                out["issues"].append(f"two_different_qs_same_handoff:{qvals}")
            for k, v in args.items():
                if isinstance(v, str) and k != "query" and ("__q" in k or k == "q"):
                    low = v.lower()
                    if ("origin" in low and "destination" in low) or (
                        re.search(r"\bfrom\b.+\bto\b", low) and len(v) > 40
                    ):
                        out["issues"].append(f"combined_in_{k}:{v[:140]}")
        if kind == "dispatch_call":
            tool = p.get("toolName") or ""
            query = p.get("query") if isinstance(p.get("query"), dict) else {}
            q = query.get("q") or query.get("address")
            out["tools"].append({"tool": tool, "status": p.get("status"), "q": q})
        if kind == "agent_speech":
            t = str(p.get("text") or p.get("message") or "").strip()
            if t:
                out["speeches"].append(t)
                if re.search(r"still checking|let me check|hang on|i.?m on it|i.ll check", t, re.I):
                    out["hold_count"] += 1
        if kind == "result":
            res = p.get("result") if isinstance(p.get("result"), dict) else {}
            out["results"].append(
                {
                    "tool": p.get("tool"),
                    "status": res.get("status"),
                    "summary": (res.get("summary") or "")[:280],
                }
            )
            if res.get("status") in ("not_capable", "failed", "error"):
                out["issues"].append(f"result_{res.get('status')}:{(res.get('summary') or '')[:140]}")
    if out["has_query"] is False:
        out["issues"].append("missing_free_text_query_on_trip_handoff")
    if not any("trip" in (h.get("tool") or "").lower() for h in out["handoffs"]):
        out["issues"].append("trip_planner_never_called")
    if len(out["handoffs"]) >= 3:
        out["issues"].append(f"multi_handoff_workaround_x{len(out['handoffs'])}")
    if out["hold_count"] >= 2:
        out["issues"].append(f"repeated_hold_phrases_x{out['hold_count']}")
    if any("two_different_qs_same_handoff" in i for i in out["issues"]):
        out["issues"].append("possible_sticky_or_split_param_handoff")
    out["issues"] = list(dict.fromkeys(out["issues"]))

    trip_res = [
        r
        for r in out["results"]
        if "trip" in (r.get("tool") or "").lower() or "plan_trip" in (r.get("tool") or "")
    ]
    if any(r.get("status") == "success" for r in trip_res):
        out["outcome"] = "PASS"
    elif any("plan_trip" in (t.get("tool") or "") for t in out["tools"]):
        pr = [
            r
            for r in out["results"]
            if "plan_trip" in (r.get("tool") or "") or "trip" in (r.get("tool") or "").lower()
        ]
        out["outcome"] = "PASS" if pr and pr[-1].get("status") == "success" else "FAIL"
    else:
        final = out["speeches"][-1] if out["speeches"] else ""
        if re.search(r"\b(board|transfer|arrive|itinerary|minutes|route)\b", final, re.I) and not re.search(
            r"can.?t|couldn.?t|unable|sorry", final, re.I
        ):
            out["outcome"] = "PARTIAL"
        else:
            out["outcome"] = "FAIL"
    out["final"] = (out["speeches"][-1] if out["speeches"] else "")[:400]
    out["handoff_tools"] = [h.get("tool") for h in out["handoffs"]]
    out["tool_names"] = list(dict.fromkeys(t.get("tool") for t in out["tools"]))
    return out


def hard_login(page) -> None:
    for attempt in range(8):
        print(f"[login] attempt {attempt + 1}", flush=True)
        try:
            page.goto(f"{BASE}/login", wait_until="domcontentloaded", timeout=90000)
            # form can be #email or type=email depending on build
            for _ in range(30):
                if page.locator("#email").count() or page.locator('input[type="email"]').count():
                    break
                if "Organizations you can access" in body(page) or (
                    "/organization" in (page.url or "") and "/login" not in (page.url or "")
                ):
                    print("[login] already in app", page.url, flush=True)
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
                    print("[login] org list ok", flush=True)
                    return
                if "/organization" in url and "/login" not in url:
                    print("[login] org url ok", url, flush=True)
                    return
                time.sleep(1)
            print("[login] still on", page.url, flush=True)
        except Exception as e:
            print("[login] error", type(e).__name__, e, flush=True)
        time.sleep(3)
    raise RuntimeError("dashboard login failed")


def run_case(page, tok: str, agent_name: str, agent_id: str, known: set, case_id: str, prompt: str, note: str) -> dict:
    print(f"\n==== {agent_name} :: {case_id}", flush=True)
    url = f"{BASE}/organization/{ORG}/agent/{agent_id}/test"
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
        return {"agent": agent_name, "id": case_id, "outcome": "ERROR", "note": "no input", "issues": ["no_input"]}

    tag = f"CMP{agent_name[:3]}{case_id[:8]}{int(time.time()) % 100000}"
    box.first.fill(f"{prompt} [{tag}]")
    page.keyboard.press("Enter")

    # Resolve conversation quickly, then poll trace until real reply/handoff (do not end early).
    cid = None
    events: list = []
    for _ in range(30):
        time.sleep(2)
        convs = api_post(tok, "/v1/conversation/list", {"orgId": ORG, "agentId": agent_id}).get("conversations") or []
        for c in convs[:12]:
            if c["id"] in known:
                continue
            tr = api_post(
                tok,
                "/v1/conversation/trace/get",
                {"orgId": ORG, "agentId": agent_id, "conversationId": c["id"]},
            )
            ev = ((tr or {}).get("trace") or {}).get("events") or []
            caller = " ".join(
                str((e.get("payload") or {}).get("text") or (e.get("payload") or {}).get("transcript") or "")
                for e in ev
                if e.get("kind") == "caller_speech"
            )
            if tag.lower() in caller.lower():
                cid = c["id"]
                events = ev
                break
        if cid:
            break

    done = False
    for i in range(75):  # up to ~150s after find
        if not cid:
            break
        time.sleep(2)
        tr = api_post(
            tok,
            "/v1/conversation/trace/get",
            {"orgId": ORG, "agentId": agent_id, "conversationId": cid},
        )
        events = ((tr or {}).get("trace") or {}).get("events") or []
        has_handoff = any(e.get("kind") == "handoff" for e in events)
        has_tool = any(e.get("kind") == "dispatch_call" for e in events)
        speeches = [
            str((e.get("payload") or {}).get("text") or "").strip()
            for e in events
            if e.get("kind") == "agent_speech"
        ]
        real_speech = [s for s in speeches if s and not s.lower().startswith("hello")]
        if has_handoff or has_tool:
            # give a bit more time for results after first handoff/tool
            if i >= 20 or any(e.get("kind") == "result" for e in events):
                done = True
                break
        if real_speech and i >= 25:
            done = True
            break
        print(f"  wait {agent_name}/{case_id} t={i*2}s handoff={has_handoff} tools={has_tool} speech={len(real_speech)}", flush=True)
    print(f"  done={done} cid={cid} events={len(events)}", flush=True)

    shot = EV / f"{agent_name}_{case_id}.png"
    page.screenshot(path=str(shot), full_page=False)
    if cid:
        known.add(cid)

    a = analyze(events)
    row = {
        "agent": agent_name,
        "agentId": agent_id,
        "id": case_id,
        "note": note,
        "prompt": prompt,
        "outcome": a["outcome"],
        "sessionId": cid,
        "trace": f"{BASE}/organization/{ORG}/agent/{agent_id}/history/{cid}?view=trace" if cid else None,
        "has_query": a["has_query"],
        "handoffs": a["handoff_tools"],
        "tools": a["tool_names"],
        "issues": a["issues"],
        "final": a["final"],
        "shot": str(shot),
    }
    (EV / f"{agent_name}_{case_id}.json").write_text(json.dumps({"row": row, "analyze": a, "events_n": len(events)}, indent=2))
    print(
        agent_name,
        case_id,
        a["outcome"],
        "issues=",
        a["issues"],
        "handoffs=",
        a["handoff_tools"],
        "tools=",
        a["tool_names"],
        flush=True,
    )
    return row


def main() -> None:
    tok = api_login()
    results = []
    with sync_playwright() as p:
        # staging dashboard resets Chromium default HTTP/2; force HTTP/1.1
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-http2", "--disable-features=UseDnsHttpsSvcb"],
        )
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        hard_login(page)

        for agent_name, agent_id in AGENTS.items():
            known = set()
            for c in (api_post(tok, "/v1/conversation/list", {"orgId": ORG, "agentId": agent_id}).get("conversations") or [])[:30]:
                known.add(c["id"])
            for case_id, prompt, note in CASES:
                try:
                    row = run_case(page, tok, agent_name, agent_id, known, case_id, prompt, note)
                except Exception as e:
                    row = {
                        "agent": agent_name,
                        "id": case_id,
                        "outcome": "ERROR",
                        "issues": [str(e)[:200]],
                        "prompt": prompt,
                        "note": note,
                    }
                    print("ERROR", agent_name, case_id, e, flush=True)
                results.append(row)
                (OUT / "RESULTS_partial.json").write_text(json.dumps(results, indent=2))
        browser.close()

    issue_keys = [
        "missing_free_text_query_on_trip_handoff",
        "trip_planner_never_called",
        "multi_handoff",
        "two_different_qs_same_handoff",
        "possible_sticky",
        "repeated_hold",
        "result_not_capable",
        "combined_in_",
    ]

    def flags(row: dict) -> dict:
        issues = row.get("issues") or []
        return {k: any(k in i for i in issues) for k in issue_keys}

    by_agent = {a: [r for r in results if r.get("agent") == a] for a in AGENTS}
    comparison = []
    for case_id, _, _ in CASES:
        s = next((r for r in by_agent["Sheldon"] if r.get("id") == case_id), {})
        w = next((r for r in by_agent["Waseem_BFT_PlatformTesting"] if r.get("id") == case_id), {})
        sf, wf = flags(s), flags(w)
        same_issues = {k: sf[k] == wf[k] for k in issue_keys}
        comparison.append(
            {
                "case": case_id,
                "Sheldon": {
                    "outcome": s.get("outcome"),
                    "issues": s.get("issues"),
                    "sessionId": s.get("sessionId"),
                    "has_query": s.get("has_query"),
                    "handoffs": s.get("handoffs"),
                    "tools": s.get("tools"),
                    "trace": s.get("trace"),
                    "final": s.get("final"),
                },
                "Waseem": {
                    "outcome": w.get("outcome"),
                    "issues": w.get("issues"),
                    "sessionId": w.get("sessionId"),
                    "has_query": w.get("has_query"),
                    "handoffs": w.get("handoffs"),
                    "tools": w.get("tools"),
                    "trace": w.get("trace"),
                    "final": w.get("final"),
                },
                "same_outcome": s.get("outcome") == w.get("outcome"),
                "same_issue_flags": same_issues,
                "all_issue_flags_match": all(same_issues.values()),
            }
        )

    s_iss = {k: any(flags(r)[k] for r in by_agent["Sheldon"]) for k in issue_keys}
    w_iss = {k: any(flags(r)[k] for r in by_agent["Waseem_BFT_PlatformTesting"]) for k in issue_keys}
    core = [
        "missing_free_text_query_on_trip_handoff",
        "trip_planner_never_called",
        "two_different_qs_same_handoff",
        "possible_sticky",
        "multi_handoff",
    ]
    same_core = all(s_iss.get(k) == w_iss.get(k) for k in core)

    report = {
        "orgId": ORG,
        "agents": AGENTS,
        "results": results,
        "comparison": comparison,
        "verdict": {
            "same_core_issues": same_core,
            "per_case_same_outcome": {c["case"]: c["same_outcome"] for c in comparison},
            "issue_presence": {"Sheldon": s_iss, "Waseem": w_iss},
        },
    }
    (OUT / "REPORT.json").write_text(json.dumps(report, indent=2))

    md = [
        "# Sheldon vs Waseem BFT PlatformTesting — same issues?",
        "",
        f"- Org: AI Dev Lab `{ORG}`",
        f"- Sheldon: `{AGENTS['Sheldon']}`",
        f"- Waseem BFT PlatformTesting: `{AGENTS['Waseem_BFT_PlatformTesting']}`",
        "",
        "## Case results",
    ]
    for c in comparison:
        md.append(f"### {c['case']}")
        md.append(
            f"- Sheldon: **{c['Sheldon']['outcome']}** issues={c['Sheldon']['issues']} session=`{c['Sheldon']['sessionId']}`"
        )
        md.append(
            f"- Waseem: **{c['Waseem']['outcome']}** issues={c['Waseem']['issues']} session=`{c['Waseem']['sessionId']}`"
        )
        md.append(f"- Same outcome: `{c['same_outcome']}` | Same issue flags: `{c['all_issue_flags_match']}`")
        if c["Sheldon"].get("trace"):
            md.append(f"- Sheldon trace: {c['Sheldon']['trace']}")
        if c["Waseem"].get("trace"):
            md.append(f"- Waseem trace: {c['Waseem']['trace']}")
        md.append("")
    md += [
        "## Issue presence across cases",
        f"- Sheldon: `{json.dumps(s_iss)}`",
        f"- Waseem: `{json.dumps(w_iss)}`",
        "",
        "## Verdict",
        f"**Same core issues on both agents: {'YES' if same_core else 'NO / PARTIAL'}**",
    ]
    (OUT / "REPORT.md").write_text("\n".join(md))
    print("\n".join(md), flush=True)
    print("Wrote", OUT, flush=True)


if __name__ == "__main__":
    main()
