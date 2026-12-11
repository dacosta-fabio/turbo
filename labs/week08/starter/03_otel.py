"""Homework: one run wrapped in OpenTelemetry spans, with a retry, a
fallback and the gate all visible.

    python labs/week08/starter/03_otel.py

No model is called. The run is the parking-vignette question from block 1:

  * search, with a timeout on every call: three attempts fail (the retries),
    then the keyword fallback answers;
  * fees, flaky: the first call returns 500, the retry succeeds;
  * the approval gate (the app's real one, `app.graph.request_approval`),
    unattended, so it records a timeout and submits nothing.

Every attempt is its own span under its step, so the retries and the
fallback are visible as spans, not only as a count. The spans are printed as
a tree and written to artifacts/week08_otel_trace.json.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2]))

from opentelemetry import trace                                  # noqa: E402
from opentelemetry.sdk.resources import Resource                 # noqa: E402
from opentelemetry.sdk.trace import TracerProvider               # noqa: E402
from opentelemetry.sdk.trace.export import SimpleSpanProcessor  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (  # noqa: E402
    InMemorySpanExporter)
from opentelemetry.trace import Status, StatusCode               # noqa: E402

import tools                                                     # noqa: E402
from faults import FaultPlan                                     # noqa: E402
from graph import validate_fee                                   # noqa: E402
from retry import StepPolicy, call_with_policy                   # noqa: E402

from app.graph import request_approval                           # noqa: E402

OUT = HERE.parents[2] / "artifacts" / "week08_otel_trace.json"
POLICY = StepPolicy(attempts=3, base_delay=0.02, jitter=True,
                    max_elapsed=3.0, on_exhausted="degrade")

exporter = InMemorySpanExporter()
provider = TracerProvider(resource=Resource.create(
    {"service.name": "remerbaach-helpdesk", "lab": "week08"}))
provider.add_span_processor(SimpleSpanProcessor(exporter))
tracer = provider.get_tracer("week08.homework")


def traced(kind: str, fn):
    """Wrap one callable so that every call is its own span."""
    counter = {"n": 0}

    def call(*args, **kwargs):
        counter["n"] += 1
        with tracer.start_as_current_span(f"{kind} #{counter['n']}") as span:
            span.set_attribute("attempt.kind", kind)
            span.set_attribute("attempt.number", counter["n"])
            try:
                value = fn(*args, **kwargs)
            except Exception as exc:          # noqa: BLE001 - recorded, re-raised
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                raise
            return value
    return call


def step(name: str, result) -> None:
    span = trace.get_current_span()
    span.set_attribute("step.outcome", result.outcome)
    span.set_attribute("step.tries", len(result.attempts))
    span.set_attribute("step.used_fallback", result.used_fallback)
    if not result.ok:
        span.set_status(Status(StatusCode.ERROR, result.outcome))


def main() -> int:
    plan = FaultPlan.parse("search:timeout@1.0,fees:flaky@1.0", seed=42)
    with tracer.start_as_current_span("run parking-vignette") as root:
        root.set_attribute("faults", "search:timeout@1.0,fees:flaky@1.0")

        with tracer.start_as_current_span("step search"):
            search = call_with_policy(
                traced("search attempt", tools.search), plan,
                "parking vignette", policy=POLICY,
                fallback=traced("search fallback", tools.keyword_fallback))
            step("search", search)

        with tracer.start_as_current_span("step fees"):
            fee = call_with_policy(
                traced("fees attempt", tools.fees), plan, "parking vignette",
                policy=POLICY, validate=validate_fee)
            step("fees", fee)

        with tracer.start_as_current_span("step gate") as span:
            payload = {"case_id": "OTEL-DEMO", "action": "file_case",
                       "arguments": {"topic": "parking vignette"},
                       "evidence": search.value, "degraded": not fee.ok}
            verdict = request_approval(payload, unattended=True)
            span.set_attribute("gate.verdict", verdict["verdict"])
            span.set_attribute("gate.by", verdict["by"])
            span.set_attribute("gate.submitted",
                               verdict["verdict"] in ("approve", "edit"))
        root.set_attribute("outcome", "gate:" + verdict["verdict"])

    spans = sorted(exporter.get_finished_spans(), key=lambda s: s.start_time)
    by_id = {s.context.span_id: s for s in spans}

    def depth(s):
        d = 0
        while s.parent is not None and s.parent.span_id in by_id:
            s, d = by_id[s.parent.span_id], d + 1
        return d

    t0 = spans[0].start_time
    rows = []
    for s in spans:
        ms = (s.end_time - s.start_time) / 1e6
        attrs = {k: v for k, v in s.attributes.items()
                 if not k.startswith("attempt.")}
        status = s.status.status_code.name
        print(f"{'  ' * depth(s)}{s.name:<24} {status:<6} {ms:7.1f} ms  "
              f"{json.dumps(attrs) if attrs else ''}")
        rows.append({
            "name": s.name, "trace_id": f"{s.context.trace_id:032x}",
            "span_id": f"{s.context.span_id:016x}",
            "parent_id": f"{s.parent.span_id:016x}" if s.parent else None,
            "start_offset_ms": round((s.start_time - t0) / 1e6, 2),
            "duration_ms": round(ms, 2), "status": status,
            "attributes": dict(s.attributes),
            "events": [e.name for e in s.events]})
    OUT.write_text(json.dumps({"spans": rows}, indent=1))
    print(f"\n{len(rows)} spans, one trace -> {OUT.relative_to(HERE.parents[2])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
