"""Run the annotated transcript sequence through the live FastAPI contract."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from app.speech import Sarvam

def replay(client, cases):
    card_url = f"/api/cards/{uuid4()}"
    card = None
    counts = Counter()
    timings = []
    failures = []
    for step, case in enumerate(cases, start=1):
        request = {
            "transcript": case["transcript"], "language": case["language"],
            "command_id": str(uuid4()), "expected_revision": card["revision"] if card else 0,
            "confirmation_token": card["pending"]["token"] if card and card["pending"] else None,
        }
        start = perf_counter()
        reply = client.post(card_url + "/commands", json=request)
        timings.append((perf_counter() - start) * 1000)
        reply.raise_for_status()
        payload = reply.json()
        card = payload["card"]
        actual = {"status": payload["status"], **{key: card[key] for key in
                  ("total_paise", "paid_paise", "revision", "finalized")}}
        expected = {key: case[key] for key in actual}
        if actual != expected:
            failures.append({"step": step, "expected": expected, "actual": actual})
        else:
            counts[case["language"]] += 1
    events = client.get(card_url + "/events").json()
    return {"cases": len(cases), "passed": sum(counts.values()), "passed_by_language": dict(counts),
            "final_due_paise": card["due_paise"], "events": len(events),
            "median_request_ms": round(median(timings), 2), "failures": failures}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", help="Run against a local server, creating a new synthetic job card")
    args = parser.parse_args()
    cases = json.loads(Path(__file__).with_name("cases.json").read_text(encoding="utf8"))
    if args.url:
        with httpx.Client(base_url=args.url, timeout=10, trust_env=False) as client:
            result = replay(client, cases)
    else:
        with TemporaryDirectory() as directory:
            with TestClient(create_app(str(Path(directory) / "eval.sqlite"), Sarvam(""))) as client:
                result = replay(client, cases)
    print(json.dumps(result, indent=2))
    raise SystemExit(bool(result["failures"]))

if __name__ == "__main__":
    main()

