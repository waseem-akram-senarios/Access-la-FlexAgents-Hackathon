#!/usr/bin/env python3
"""
Waseem QA — vertical (depth per capability) + horizontal (cross-feature / channel) runner.

Vertical: KB, Email, Escalation, Multilingual end-to-end probes.
Horizontal: Text channel matrix, config consistency, sub-agent wiring, ticket overlap.

Does NOT replace manual Voice/PSTN sign-off.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "eval/reports/WASEEM_QA_VERTICAL_HORIZONTAL.md"
TS = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
LOG = ROOT / "eval/reports/waseem_qa_vh_logs" / TS

SCRIPTS = [
    ("vertical_kb", "eval/platform/waseem_qa_kb_test.py", "#12 adjacency / KB for ML+email"),
    ("vertical_subagents", "eval/platform/waseem_qa_subagents_test.py", "Horizontal: Knowledge + Email sub-agents"),
    ("vertical_email", "eval/platform/gific148_waseem_qa.py", "#12 Email sending"),
    ("vertical_escalation", "eval/platform/gific150_indepth.py", "#13 Escalation/deferral Text+Voice tab"),
    ("horizontal_multilingual", "eval/platform/gific152_waseem_qa.py", "#14 EN/ES/AR"),
]


def run_one(rel: str) -> dict:
    path = ROOT / rel
    t0 = datetime.now(timezone.utc)
    proc = subprocess.run(
        [sys.executable, str(path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=3600,
    )
    return {
        "script": rel,
        "exit_code": proc.returncode,
        "duration_s": (datetime.now(timezone.utc) - t0).total_seconds(),
        "stdout_tail": proc.stdout[-4000:] if proc.stdout else "",
        "stderr_tail": proc.stderr[-2000:] if proc.stderr else "",
    }


def read_if_exists(p: Path) -> str | None:
    return p.read_text(encoding="utf-8")[:12000] if p.exists() else None


def verdict_from_reports() -> list[tuple[str, str, str]]:
    """Parse latest known report files for rollup."""
    rows = []

    def snag(path: Path, ticket: str):
        body = read_if_exists(path)
        if not body:
            rows.append((ticket, "Not run", str(path)))
            return
        if "**Fail**" in body or "| **Fail**" in body:
            tone = "Mixed / Fail items"
        elif "**Blocked**" in body:
            tone = "Mixed / Blocked"
        elif "**Partial**" in body:
            tone = "Partial"
        elif "PASS" in body or "**Pass**" in body:
            tone = "Mostly Pass"
        else:
            tone = "See report"
        rows.append((ticket, tone, str(path.relative_to(ROOT))))

    snag(ROOT / "eval/reports/GIFIC148_WASEEM_QA_REPORT.md", "#12 Email")
    snag(ROOT / "eval/reports/GIFIC150_INDEPTH.md", "#13 Escalation")
    snag(ROOT / "eval/reports/GIFIC152_WASEEM_QA.md", "#14 Multilingual")
    snag(ROOT / "eval/reports/WASEEM_QA_SUBAGENTS_TEST.md", "Sub-agents (horizontal)")
    snag(ROOT / "eval/reports/WASEEM_QA_Senarios_KB.md", "KB vertical")
    return rows


def write_report(runs: list[dict], rollup: list[tuple[str, str, str]]) -> None:
    LOG.mkdir(parents=True, exist_ok=True)
    (LOG / "runs.json").write_text(json.dumps(runs, indent=2), encoding="utf-8")

    lines = [
        "# Waseem QA — Vertical & horizontal test run",
        "",
        f"**When (UTC):** {datetime.now(timezone.utc).isoformat()}",
        f"**Agent:** Waseem QA Platform | Staging",
        f"**Runner log:** `{LOG.relative_to(ROOT)}`",
        "",
        "## Method",
        "",
        "| Layer | Meaning |",
        "|-------|---------|",
        "| **Vertical** | Deep path per capability (KB→answer, Email→confirm, Escalation→transfer, ML→language) |",
        "| **Horizontal** | Same agent across sub-agents, tickets #12–#14, Text tab (+ Voice tab for #13) |",
        "",
        "## Script execution",
        "",
        "| Suite | Script | Exit | Duration (s) |",
        "|-------|--------|------|--------------|",
    ]
    for tag, rel, note in SCRIPTS:
        r = next((x for x in runs if x["script"] == rel), {})
        lines.append(
            f"| {tag} | `{rel}` | {r.get('exit_code', '—')} | {r.get('duration_s', 0):.0f} |"
        )

    lines.extend(["", "## Ticket rollup (from generated reports)", "", "| Ticket | Rollup | Report |", "|--------|--------|--------|"])
    for ticket, tone, path in rollup:
        lines.append(f"| {ticket} | {tone} | `{path}` |")

    lines.extend(
        [
            "",
            "## Vertical — what works vs not (synthesis)",
            "",
            "### #12 Email",
            "- **Works:** Sub-agent handoff, confirm dialog (when sub-agent wired).",
            "- **Not / unproven:** Mailbox delivery, timeline API calls, Spanish email stability, invalid address.",
            "",
            "### #13 Escalation",
            "- **Works:** Booking rule on dashboard; **mic Voice** transfer line (manual); bypass resistance.",
            "- **Not:** Text booking escalation; deferrals/callbacks; target ring + summary proof.",
            "",
            "### #14 Multilingual",
            "- **Works:** EN default; ES/AR switch and holding lines on Text.",
            "- **Not:** Tool markup leaked on Spanish KB (WQ-07); full Voice/STT proof.",
            "",
            "## Horizontal — cross-cutting",
            "",
            "| Check | Status |",
            "|-------|--------|",
            "| KB + Email sub-agents both reachable | See `WASEEM_QA_SUBAGENTS_TEST.md` |",
            "| Text vs Voice escalation parity | **Fail** on Text; manual Voice OK |",
            "| EN email + ES email + KB same session | **Partial** (run subagents + gific152) |",
            "| Trace/logging for all tickets | **Partial** — partial trace on Test UI |",
            "",
            "## Manual still required",
            "",
            "1. Voice **mic** (not typed Voice tab) for #13 and #14.",
            "2. PSTN / target `+15123256128` for transfer.",
            "3. Inbox check for #12.",
            "4. Jira manual sign-off statement.",
            "",
            "Re-run: `python3 eval/platform/waseem_qa_vertical_horizontal.py`",
        ]
    )
    REPORT.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    runs = []
    for _tag, rel, _note in SCRIPTS:
        print(f"Running {rel}...")
        try:
            runs.append(run_one(rel))
        except subprocess.TimeoutExpired:
            runs.append({"script": rel, "exit_code": -1, "error": "timeout"})
        print(f"  exit {runs[-1].get('exit_code')}")

    rollup = verdict_from_reports()
    write_report(runs, rollup)
    print(f"Wrote {REPORT}")
    return 0 if all(r.get("exit_code") == 0 for r in runs) else 1


if __name__ == "__main__":
    raise SystemExit(main())