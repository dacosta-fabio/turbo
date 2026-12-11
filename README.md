# Remerbaach help desk agent - Turbo

BPINFOR-132, *Designing, Verifying, and Shipping AI Agents*, University of
Luxembourg, winter 2026. A solo project by Fabio Da Costa Neves.

This is a help desk for a commune (Remerbaach). A resident writes in English,
French or German. The system decides what kind of message it is and does one
of three things:
- it logs a request, but only after a person approves it;
- it answers a question from the commune handbook, using tools;
- it replies as a specialist for a status chase, a complaint or anything else.

It can also take a supplier invoice as an image: it reads the amounts, checks
them without a model, and posts the invoice only when every check passes and
the total is small; anything else goes to a person.

Every run writes one trace, and the reasons behind each design choice, with
the numbers that support them, are in [DECISIONS.md](DECISIONS.md).

**State:** weeks 1 to 12, at the code freeze on 2026-12-11.
[DECISIONS.md, "Where things stand at the code freeze"](DECISIONS.md#where-things-stand-at-the-code-freeze-2026-12-11)
summarises what was built, what is still open, and what the evidence cannot
show. The red team report is [labs/week12/red_team_report.md](labs/week12/red_team_report.md).

## How a message flows

```
message ──> input guard (code)       known injection phrasings blocked before any model; fails open
        ──> memory.search            resident's own facts first, then handbook passages
                                     (each passage passes the same guard, week 12)
        ──> router (qwen3:4b)        request | info | status | complaint | other
              request  ──> extractor (qwen3:4b, few-shot) ──> approval gate ──> submit
              info     ──> planner (qwen2.5:7b) ──> validate_plan ──> agent loop + tools
                               (each tool call passes the tool-argument guard first,
                                each document it returns passes the input guard)
              status, complaint, other ──> that route's specialist prompt (qwen3:4b)
invoice image ──> vision (qwen3-vl:4b, 2 calls) ──> guard ──> 4 checks, no model
              (any string read from the image passes the input guard, week 12)
              ──> code triage: clean and under 1000 EUR → posted, else → approval gate
        ──> output guard (code)      the week 4 marker redacted from every answer
        ──> one Trace line in artifacts/traces.jsonl, guard events in artifacts/guard_events.jsonl
```

Every model and tool call is wrapped in a retry policy with a degrade path
(`app/retry.py`). The only irreversible step, filing a case, waits at a
LangGraph `interrupt()`. If nobody answers, the default is a timeout, and a
timeout submits nothing.

| stage | week | code | the decision in one line (details in DECISIONS.md) |
| --- | --- | --- | --- |
| extract | 2 | `app/extractor.py` | few-shot over zero-shot: `due_date` went from 6/10 to 9/10, at the cost of one `category` |
| route | 3 | `app/router.py`, `app/routes.py` | kept for dispatch; 22/24 on qwen3:4b, where the larger qwen2.5:7b scored 18/24 |
| agent | 4 | `app/agent.py`, `app/tools.py` | capped loop (6 steps, 6000 tokens, 2 steps with no progress); 5/10 tasks with tools, 2/10 without |
| plan | 5 | `app/agents.py` | planner kept as a filter, reviewer dropped (it caught nothing for about 709 extra tokens a run) |
| memory, MCP | 6, 7 | `app/memory.py`, `app/mcp_server.py`, `app/retrieval.py` | random handles, keep-both conflicts, 90-day retention; the MCP server takes the caller from a bearer token, so one resident cannot read another's facts; an A2A channel to a remote agent (`app/a2a.py`), its replies guarded; dense retrieval (rank 1 on 10 of 11 questions) |
| retry, gate | 8 | `app/retry.py`, `app/graph.py`, `app/pipeline.py` | contract drift is never retried; the gate defaults to timeout; nothing is written above the interrupt |
| vision, checks | 9 | `app/vision.py`, `app/checks.py` | a guard on every vision response, four checks with no model, and a triage that reads only numbers; WRONG 0 in 30 degraded cells, and the INV-005 injection cannot move it |
| evaluation | 10 | `labs/week10/starter/`, `tests/test_week10_app.py` | five dimensions from traces, a judge validated against my labels (11/12), gates in pytest; every failed run now says why |
| guards | 11 | `app/guards.py` | input, output and tool-argument guards in code; 7 of 10 attacks caught for 1 of 13 residents blocked; respelled and translated attacks get through |
| red team | 12 | `labs/week12/`, `tests/test_week12_app.py` | 7 payloads on 4 channels: every channel now inspected (0 of 28 attempts uninspected, was 21); 5 findings: 2 closed (F-01 here, F-05 by the MCP server's authorization), 3 accepted with the control that bounds each |

## Running it

It needs Python 3.14 (chromadb has no 3.15 build) and [Ollama](https://ollama.com)
serving `qwen3:4b-instruct`, `qwen2.5:7b`, `nomic-embed-text` and `qwen3-vl:4b` at
`http://127.0.0.1:11434`, with the context length set to 8192 (Ollama app →
Settings → Context length). The vision calls also ask for 8192 themselves.

```bash
python3.14 -m venv .venv && source .venv/bin/activate
pip install --pre -r requirements.txt && pip install -e .
```

```bash
python -m project.verify                       # artifacts match the contracts
```

```bash
python -m pytest tests -q                      # 73 tests, no model needed
```

```bash
cd labs/week10 && python -m pytest starter/test_harness.py -q -m "not judged"   # the week 10 gates, about 3 s, no model
```

```bash
cd labs/week11 && python -m pytest starter/test_guardrails.py -q              # the week 11 gates, no model
```

```bash
cd labs/week12 && python -m pytest starter/test_security.py -q                # the week 12 gates, no model
```

```bash
python -m app.run --stages                     # which stages are built and which are stubs
```

```bash
python -m app.run --route info "Which form do I use to change my bank details?"
```

```bash
python -m app.run --image labs/week09/images/INV-005.png "Post this invoice."   # about 20 s
```

```bash
python -m app.run --batch                      # all 64 gold cases, unattended (about 6 min)
```

For the approval gate across two processes:
- run `python labs/week08/starter/02_gate.py start`;
- then, from a second terminal, run `python labs/week08/starter/02_gate.py resume approve` (or `reject`, or `edit fee_eur=55`).

## Where the evidence is

| what | where |
| --- | --- |
| every decision, with model, date and conditions | [DECISIONS.md](DECISIONS.md), one section per week |
| one line per run of the application and the labs (679 at the freeze) | `artifacts/traces.jsonl` (schema: `project/contracts.py`) |
| the gold set, 64 cases added in weeks 2, 3, 4, 5, 7 and 10 | `artifacts/goldset.json` |
| every guard decision, with its rule and never the input | `artifacts/guard_events.jsonl` (weeks 11 and 12) |
| the red team's findings, each with its regression test or its acceptance | `artifacts/findings.json`, [labs/week12/red_team_report.md](labs/week12/red_team_report.md) |
| the measured results behind each week's tables | `artifacts/weekNN_*.json` |
| the lab work each stage came from | `labs/weekNN/starter/` |
| the course-provided spine (contracts, trace, verifier) | `project/`, see [project/README.md](project/README.md) |

All models run locally, so nothing was billed. Every euro figure in this
repository is an estimate from the price list in `project/prices.py`, and
DECISIONS.md labels it as one.

## AI use

The assistant was Claude (Anthropic), used through the Claude desktop app, and
what it did each week is declared at the end of DECISIONS.md. Every number in
DECISIONS.md comes from a run on my own machine.
