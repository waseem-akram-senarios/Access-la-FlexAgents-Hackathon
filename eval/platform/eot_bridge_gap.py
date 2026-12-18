#!/usr/bin/env python3
"""Measure the end-of-turn to bridge gap on a FlexAgents replay.

The gap is the bridge card's time minus the end-of-turn card for the same
turn. The lane label "700 ms · heard +0.0s" is the planned wait and the
audio start after the bridge fires. It is not this gap.

Which end-of-turn card to use:

- A dot whose probability is under the threshold did not end the turn.
  Do not measure from it.
- When a prediction passes the threshold, the card time is that
  prediction. The replay shows it as "EOT {delay} · p=…".
- When no prediction passes, the card is the later end-of-turn record.
  The replay shows it as "EOT {endpointing}ms" with no probability.

The card "When" clock is the trace time cut down to a tenth of a second.
Pass or fail uses the exact millisecond gap. The default limit is 700 ms.

    python eval/platform/eot_bridge_gap.py <replay-url>
    python eval/platform/eot_bridge_gap.py <replay-url> --limit 700

Reads FLEXAGENTS_USERNAME and FLEXAGENTS_PASSWORD from the environment
or from a .env file in the repo root. Prints a table and exits 1 when
any gap is over the limit.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

API = os.environ.get("FLEXAGENTS_API", "https://api-staging.flexagents.ai")
LIMIT_MS = 700

URL_RE = re.compile(
    r"/organization/(?P<org>[0-9a-f]+)/agent/(?P<agent>[0-9a-f]+)/history/(?P<cid>[0-9a-f]+)"
)


def card_clock(ms: int) -> str:
    """Replay card When. The dashboard cuts the time down to a tenth."""
    tenths = ms // 100
    whole = tenths / 10
    minutes = int(whole // 60)
    seconds = whole - minutes * 60
    return f"{minutes:02d}:{seconds:04.1f}"


def exact_clock(ms: int) -> str:
    seconds = ms / 1000
    minutes = int(seconds // 60)
    return f"{minutes:02d}:{seconds - minutes * 60:06.3f}"


def login() -> str:
    body = json.dumps(
        {
            "email": os.environ["FLEXAGENTS_USERNAME"],
            "password": os.environ["FLEXAGENTS_PASSWORD"],
        }
    ).encode()
    req = urllib.request.Request(
        API + "/v1/auth/login",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    return json.load(urllib.request.urlopen(req, timeout=60))["accessToken"]


def fetch_trace(token: str, org: str, agent: str, cid: str) -> dict:
    body = json.dumps(
        {"orgId": org, "agentId": agent, "conversationId": cid}
    ).encode()
    req = urllib.request.Request(
        API + "/v1/conversation/trace/get",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
    )
    return json.load(urllib.request.urlopen(req, timeout=180))["trace"]


def parse_target(value: str) -> tuple[str, str, str]:
    match = URL_RE.search(value)
    if match:
        return match.group("org"), match.group("agent"), match.group("cid")
    parts = value.split(",")
    if len(parts) == 3:
        return parts[0], parts[1], parts[2]
    raise SystemExit(
        "Pass a replay URL, or org,agent,conversation as one comma-separated value."
    )


def measure(events: list[dict]) -> list[dict]:
    predictions = []
    eous = []
    bridges = []
    audios = []
    caller = []
    for event in events:
        payload = event.get("payload") or {}
        kind = event["kind"]
        if kind == "metrics" and payload.get("type") == "eot_prediction":
            predictions.append(event)
        elif kind == "metrics" and payload.get("type") == "eou":
            eous.append(event)
        elif kind == "bridge":
            bridges.append(event)
        elif kind == "bridge_audio":
            audios.append(event)
        elif kind == "caller_speech" and payload.get("isFinal") and payload.get("text"):
            caller.append(event)

    rows = []
    for bridge in bridges:
        payload = bridge.get("payload") or {}
        speech = payload.get("speechId")
        eou = next(
            (item for item in eous if (item.get("payload") or {}).get("speechId") == speech),
            None,
        )
        # The turn is the end-of-turn record that carries this bridge's speech.
        # Predictions from earlier turns must not be reused.
        if eou:
            earlier = [item for item in eous if item["t"] < eou["t"]]
            window_start = earlier[-1]["t"] if earlier else 0
            window_end = eou["t"]
        else:
            earlier_rows = [row["end_t"] for row in rows]
            window_start = earlier_rows[-1] if earlier_rows else 0
            window_end = bridge["t"]
        window = [
            item for item in predictions if window_start < item["t"] <= window_end
        ]
        passed = [
            item
            for item in window
            if (item.get("payload") or {}).get("probability", 0)
            >= (item.get("payload") or {}).get("threshold", 1)
        ]
        ignored = [item for item in window if item not in passed]
        if passed:
            # The replay card is the prediction that passed, a few ms before the eou.
            end = passed[-1]
            end_kind = "eot_prediction"
        elif eou:
            # No prediction passed. The replay card is the eou itself.
            end = eou
            end_kind = "eou"
        else:
            end = None
            end_kind = "unmatched"
        if end is None:
            continue
        audio = next(
            (item for item in audios if (item.get("payload") or {}).get("speechId") == speech),
            None,
        )
        heard_t = audio["t"] if audio else None
        said = ""
        for line in caller:
            if line["t"] <= bridge["t"]:
                said = (line.get("payload") or {}).get("text") or said
        end_payload = end.get("payload") or {}
        gap = bridge["t"] - end["t"]
        heard_gap = (heard_t - end["t"]) if heard_t is not None else None
        rows.append(
            {
                "caller": said,
                "bridge": payload.get("text"),
                "speech_id": speech,
                "end_kind": end_kind,
                "end_seq": end["seq"],
                "end_t": end["t"],
                "end_card": card_clock(end["t"]),
                "end_exact": exact_clock(end["t"]),
                "probability": end_payload.get("probability"),
                "threshold": end_payload.get("threshold"),
                "endpointing_ms": end_payload.get("eouDelayMs", end_payload.get("delayMs")),
                "bridge_seq": bridge["seq"],
                "bridge_t": bridge["t"],
                "bridge_card": card_clock(bridge["t"]),
                "bridge_exact": exact_clock(bridge["t"]),
                "delay_ms": payload.get("delayMs"),
                "gap_ms": gap,
                "heard_ms": heard_gap,
                "first_audio_ms": (audio.get("payload") or {}).get("firstAudioAfterTriggerMs")
                if audio
                else None,
                "ignored": [
                    {
                        "seq": item["seq"],
                        "card": card_clock(item["t"]),
                        "exact": exact_clock(item["t"]),
                        "probability": (item.get("payload") or {}).get("probability"),
                    }
                    for item in ignored
                ],
            }
        )
    return rows


def render(cid: str, rows: list[dict], limit: int) -> int:
    print(f"Call {cid}")
    print(f"Limit {limit} ms. Gap = bridge time − end-of-turn time for the same turn.")
    print()
    over = 0
    for row in rows:
        gap = row["gap_ms"]
        if gap > limit:
            over += 1
            mark = f"{gap - limit} ms over"
        else:
            mark = f"{limit - gap} ms under"
        heard = f"{row['heard_ms']} ms" if row["heard_ms"] is not None else "no audio event"
        print(f"{row['bridge']!r}  {mark}")
        print(f"  caller: {row['caller']!r}")
        print(
            f"  end of turn #{row['end_seq']} {row['end_kind']}  "
            f"card {row['end_card']}  exact {row['end_exact']}"
        )
        print(
            f"  bridge #{row['bridge_seq']}  "
            f"card {row['bridge_card']}  exact {row['bridge_exact']}  "
            f"planned wait {row['delay_ms']} ms"
        )
        print(f"  gap {gap} ms   heard {heard}")
        for skipped in row["ignored"]:
            print(
                f"  do not measure from #{skipped['seq']} "
                f"card {skipped['card']} (p={skipped['probability']}, under the threshold)"
            )
        print()
    print(f"{over} of {len(rows)} bridges over {limit} ms")
    return over


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", help="Replay URL, or org,agent,conversation")
    parser.add_argument("--limit", type=int, default=LIMIT_MS, help="Max gap in ms")
    args = parser.parse_args()
    org, agent, cid = parse_target(args.target)
    trace = fetch_trace(login(), org, agent, cid)
    rows = measure(trace.get("events") or [])
    over = render(cid, rows, args.limit)
    if over:
        sys.exit(1)


if __name__ == "__main__":
    main()
