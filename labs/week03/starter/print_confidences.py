"""Scratch helper for TODO 3a: look at the confidences before picking a floor.

    python labs/week03/starter/print_confidences.py

Runs the classifier live over the 24 queries and prints, per query, the gold
route, the predicted route, the confidence, and whether the evidence span is
really in the message. It writes nothing to artifacts/ and can be deleted
once CONFIDENCE_FLOOR is set.
"""

from __future__ import annotations

from openai import OpenAI

from queries import QUERIES
from router import classify

from project.models import BASE_URL, API_KEY, SMALL


def main() -> int:
    client = OpenAI(base_url=BASE_URL, api_key=API_KEY)
    right, wrong = [], []
    print(f"{'id':<6}{'gold':<11}{'pred':<11}{'conf':>6}  ev_ok  right")
    for q in QUERIES:
        d, _ = classify(client, q.text, SMALL.name)
        if d is None:
            print(f"{q.id:<6}{q.route:<11}{'INVALID':<11}")
            continue
        ev_ok = bool(d.evidence.strip()) and d.evidence in q.text
        ok = d.route == q.route
        (right if ok else wrong).append(d.confidence)
        print(f"{q.id:<6}{q.route:<11}{d.route:<11}{d.confidence:>6.2f}  "
              f"{str(ev_ok):<6} {ok}")
    for label, vals in (("right", right), ("wrong", wrong)):
        if vals:
            print(f"\n{label}: n={len(vals)} min={min(vals):.2f} "
                  f"max={max(vals):.2f} sorted={sorted(vals)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
