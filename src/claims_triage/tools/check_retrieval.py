import json
from pathlib import Path

from claims_triage.tools.search import search


def main():
    checks = json.loads(
        Path("eval/datasets/retrieval_checks.json").read_text(encoding="utf-8")
    )
    hits = 0
    for c in checks:
        ids = [h["id"] for h in search(c["question"], top=5)]
        ok = c["expected_id"] in ids
        hits += ok
        status = "PASS" if ok else "FAIL"
        print(
            f"{status}  {c['question']}\n"
            f"      expected {c['expected_id']}, got {ids}"
        )
    print(f"\nhit@3: {hits}/{len(checks)}")


if __name__ == "__main__":
    main()
