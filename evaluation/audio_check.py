"""Compare real recordings with expected intents without writing job cards.

Usage: python -m evaluation.audio_check --url http://127.0.0.1:8000 manifest.json
See evaluation/audio-manifest.example.json for format. Use consented recordings.
"""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
from statistics import median
from time import perf_counter

import httpx

from app.parser import Clarify, parse

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    cases = json.loads(args.manifest.read_text(encoding="utf-8"))
    observations = []
    times = []
    with httpx.Client(base_url=args.url, timeout=25, trust_env=False) as client:
        for case in cases:
            file = args.manifest.parent / case["file"]
            start = perf_counter()
            with file.open("rb") as audio:
                response = client.post("/api/speech/transcribe", files={"file": (file.name, audio)},
                                       data={"language": case["language"]})
            elapsed = round((perf_counter() - start) * 1000)
            record = {"file": file.name, "condition": case["condition"], "language": case["language"], "ms": elapsed}
            if response.is_success:
                transcript = response.json()["transcript"]
                try:
                    actual = asdict(parse(transcript, case.get("existing", [])))
                except Clarify:
                    actual = {"kind": "clarify"}
                record.update(transcript=transcript, actual=actual, expected=case["expected"], matched=actual == case["expected"])
                times.append(elapsed)
            else:
                record.update(error=response.status_code, matched=False)
            observations.append(record)
    passed = sum(row["matched"] for row in observations)
    print(json.dumps({"matched": passed, "cases": len(cases), "median_stt_ms": median(times) if times else None,
                      "observations": observations}, ensure_ascii=True, indent=2))
    raise SystemExit(not cases or passed != len(cases))

if __name__ == "__main__":
    main()

