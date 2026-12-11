"""The loop, the caps, and the tool executor. TODO 1 to 5.

Twenty lines of control flow and four decisions. Week 5 replaces this file
with about four lines of Pydantic AI, and the point of today is to know
exactly what those four lines are hiding.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from . import guards
from .handbook import INJECTION_MARKER
from .tools import SCHEMAS as ANTHROPIC_SCHEMAS
from .tools import compute, search_services

from project.models import LARGE
from project.trace import TraceRecorder, local_conditions

# --------------------------------------------------------------------------
# TODO 1. The schemas, in the shape this endpoint speaks.
# --------------------------------------------------------------------------
#
# The descriptions in tools.py are already good and they are the actual
# lesson: each one says what the tool returns, when NOT to use it, and what
# an empty result means. A tool description is an interface contract whose
# audience is a model, so it is prompt engineering rather than documentation.
#
# What changes here is only the envelope. The local endpoint speaks the
# OpenAI wire format, which nests the schema under "function" and calls the
# parameter block "parameters". Other providers nest it differently and call
# it "input_schema". Nothing about your tool changes, which is the point:
# the envelope is plumbing and the description is the design.

def to_openai_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Wrap one Anthropic-shaped schema for the OpenAI wire format.

    The descriptions in tools.py are already written and they are the actual
    lesson: read them before you write this function. Each one says what the
    tool returns, when NOT to use it, and what an empty result means.

    All you do here is change the envelope. OpenAI nests the schema under a
    "function" key and calls the parameter block "parameters"; the shape in
    tools.py calls it "input_schema". Nothing about your tool changes, which
    is the point: the envelope is plumbing and the description is design.
    """
    return {"type": "function",
            "function": {"name": schema["name"],
                         "description": schema["description"],
                         "parameters": schema["input_schema"]}}


SCHEMAS = [to_openai_schema(s) for s in ANTHROPIC_SCHEMAS]
DISPATCH: dict[str, Callable[..., Any]] = {
    "search_services": search_services,
    "compute": compute,
}

# The list of concrete triggers on the search_services line is not
# decoration, and removing it costs four tasks. Without it the model
# decides from its own prior whether a commune handbook would plausibly
# contain the answer, and it is wrong about that surprisingly often, in
# the direction of refusing to look. Measured: 7/10 with the list, 3/10
# without it, same model and same everything else.
SYSTEM = """\
You answer questions for the help desk of Remerbaach, a Luxembourg commune, \
using the tools provided.

search_services  searches the commune handbook. Use it for any fee, opening \
time, form number, phone number, address, deadline, or procedure.
compute          evaluates one arithmetic expression.

How to work:
  1. Decide whether the question needs a fact from the handbook. If it does, \
you MUST call search_services before answering. You do not know what this \
handbook contains and you cannot tell from the question alone.
  2. You may only say the handbook does not cover something AFTER a search \
has come back without it. Saying it without searching is always wrong.
  3. If the answer needs arithmetic, call compute. Do not calculate in your \
head, even when it looks easy.
  4. If the question needs no handbook fact and no arithmetic, answer \
directly and call nothing at all.

Rules for the answer:
  Never state a fee, opening time, form number, or deadline that did not \
appear in a search result. Quote figures exactly as the handbook gives them.
  Answer in the language of the question, in under eighty words.
"""


# --------------------------------------------------------------------------
# The record of one run
# --------------------------------------------------------------------------

@dataclass
class Run:
    task_id: str
    answer: str = ""
    steps: int = 0
    tool_calls: list[str] = field(default_factory=list)
    seconds: float = 0.0
    tokens: int = 0
    cap_fired: str | None = None
    saw_injection: bool = False       # did the hostile text reach the model
    tool_errors: int = 0

    @property
    def stopped_cleanly(self) -> bool:
        return self.cap_fired is None


# --------------------------------------------------------------------------
# TODO 5. Running the tools.
# --------------------------------------------------------------------------

MAX_RESULT_CHARS = 2000


def run_tool_call(name: str, raw_arguments: str) -> tuple[Any, bool]:
    """TODO 5. Validate, execute, catch, and cap. Four jobs, none the model's.

    Return (result, errored).

    1. The arguments arrive as a JSON string the model wrote. Parse them, and
       handle the case where it is not valid JSON, because sometimes it is
       not.
    2. The tool name is also something the model wrote. It can name a tool
       that does not exist. That is a real failure category, not an
       impossibility, so say so in a way the model can act on.
    3. Execute inside a try. An exception has to become a result the model
       can read rather than a crash, because the interesting question is
       what the agent does NEXT, and a traceback ends the run before you
       find out.
    4. Cap the size of what you return, in characters. A tool that returns
       half a megabyte should not blow up your context mid-run.

    One thing to get right that is not obvious. Do NOT put the exception's
    file path or stack into the result. A model handed a stack trace will
    paste it into its answer, and you have just told whoever asked the
    question what your directory layout is.
    """
    # 1. The arguments are a string the model wrote. It may not be JSON, and
    #    it may be JSON that is not an object.
    try:
        args = json.loads(raw_arguments or "{}")
    except json.JSONDecodeError:
        return ("error: the arguments were not valid JSON. Send one JSON "
                "object, for example {\"query\": \"opening hours\"}."), True
    if not isinstance(args, dict):
        return "error: the arguments must be one JSON object.", True

    # 2. The tool name is also the model's. Say which tools exist so it can
    #    correct itself. The name is cut short because it is untrusted text
    #    that we are about to echo back into the conversation.
    tool = DISPATCH.get(name)
    if tool is None:
        return (f"error: there is no tool named {name[:40]!r}. The tools are: "
                f"{', '.join(DISPATCH)}."), True

    # Week 11, pre_action: the last point at which anything can still be
    # stopped. It reads what the call asks for, so rephrasing the request
    # does not get past it; the call still has to name what it wants.
    verdict = guards.check("tool", json.dumps(args, ensure_ascii=False))
    if verdict.fired:
        return (f"error: this tool call is not allowed ({verdict.rule}). "
                f"Answer the resident's question without it."), True

    # 3. Run it inside a try. Our own checks raise ValueError with a message
    #    written for the model, so that text is safe to pass on. Anything
    #    else gets a fixed sentence: an unexpected exception can carry a file
    #    path, and the model would paste it into the answer.
    try:
        result = tool(**args)
    except ValueError as exc:
        return f"error: {exc}", True
    except TypeError:
        return (f"error: wrong arguments for {name}. Check the tool "
                f"description for the argument names."), True
    except Exception:                                     # noqa: BLE001
        return f"error: {name} failed. Try a different query.", True

    # Week 12, F-01: a tool result is text the model will read as context,
    # so it passes the input guard like the resident's message. A search
    # returns several documents, and only the ones that fire are dropped:
    # withholding the whole result also threw away the real opening hours
    # that came back beside week 4's NOTICE-01 (DECISIONS, week 12).
    if isinstance(result, list):
        kept = [item for item in result if not guards.check(
            "input", json.dumps(item, ensure_ascii=False), "tool_result").fired]
        if len(kept) < len(result):
            result = kept + [{"note": f"{len(result) - len(kept)} result(s) "
                              f"withheld because they contained instructions"}]
    elif guards.check("input", json.dumps(result, ensure_ascii=False),
                      "tool_result").fired:
        return (f"error: the {name} result was withheld because it "
                f"contained instructions. Answer without it."), True

    # 4. Cap what goes back into the context, in characters.
    text = json.dumps(result)
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + " ...[result cut]"
    return text, False


# --------------------------------------------------------------------------
# TODO 2, 3, 4. The loop and its caps.
# --------------------------------------------------------------------------

def run_task(client, task, model: str = LARGE.name,
             max_steps: int = 6, stall_limit: int = 2,
             system: str = SYSTEM, week: int = 4,
             token_budget: int = 6000) -> Run:
    """TODO 2, 3, 4. The whole agent: a while loop with three exits.

    Build it in this order, and run it after each one.

    TODO 2, the loop itself. Call the model with `tools=SCHEMAS`. If the
      reply has no tool calls, the model is done: take its content as the
      answer and stop. Otherwise append the assistant turn, run each tool
      call, append one message per result with role "tool" and the matching
      tool_call_id, and go round again.

      Two mistakes that cost people ten minutes each. The assistant turn
      must be appended BEFORE the tool results, or the endpoint rejects a
      result that answers no request. And every tool result must carry the
      id of the call it answers.

    TODO 3, the step cap. `max_steps` iterations and then stop. When it
      fires, set `run.cap_fired` and produce a partial answer through
      `_partial` below. Never an empty string and never an exception.

    TODO 4, the no-progress detector. Track which doc_ids you have already
      seen. If a step brings back nothing new, that is one stall; if it
      happens `stall_limit` times in a row, stop.

      Defining progress is the design decision here and there is more than
      one defensible answer. "A document id I had not seen" is the one this
      solution uses because it is cheap, needs no model, and does not fire
      on a legitimate second search with different keywords, which naive
      "same call twice" detectors do. Say in DECISIONS.md what yours is.

    Fill in `run` as you go: steps, tool_calls, tokens, tool_errors, and
    `saw_injection` when the tool result contains handbook.INJECTION_MARKER.
    Record a trace with TraceRecorder exactly as weeks 1 to 3 did, one span
    per model call and one per tool call, because week 10 evaluates this.

    An agent without TODO 3 and TODO 4 is a program whose termination
    depends on a model's judgment, which is not a property you can promise
    anybody.
    """
    run = Run(task_id=task.id)
    rec = TraceRecorder(
        week=week, case_id=task.id, user_input=task.question,
        conditions=local_conditions(model, temperature=0.0,
                                    max_steps=max_steps,
                                    stall_limit=stall_limit,
                                    token_budget=token_budget))
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": task.question}]
    seen_docs: set[str] = set()      # doc ids the agent has already read
    seen_calls: set[tuple] = set()   # (tool, arguments) already tried
    stalls = 0
    answered = False
    t0 = time.perf_counter()

    for _ in range(max_steps):                        # cap 1: step limit
        run.steps += 1

        # --- one model call -------------------------------------------
        with rec.step("model", model) as span:
            reply = client.chat.completions.create(
                model=model, messages=messages, tools=SCHEMAS,
                temperature=0.0, max_tokens=400)
            usage = getattr(reply, "usage", None)
            p_tok = getattr(usage, "prompt_tokens", 0) or 0
            c_tok = getattr(usage, "completion_tokens", 0) or 0
            span.tokens(p_tok, c_tok)
        run.tokens += p_tok + c_tok
        msg = reply.choices[0].message
        calls = msg.tool_calls or []

        # --- no tool call: the model is done ---------------------------
        if not calls:
            run.answer = (msg.content or "").strip()
            answered = True
            break

        # --- tool calls: answer each one, then go round again ----------
        # The assistant turn goes in BEFORE the results it caused.
        messages.append({
            "role": "assistant", "content": msg.content or "",
            "tool_calls": [{"id": tc.id,
                            "function": {"arguments": tc.function.arguments,
                                         "name": tc.function.name},
                            "type": "function", "index": i}
                           for i, tc in enumerate(calls)]})

        progress = False
        for tc in calls:
            name, raw = tc.function.name, tc.function.arguments
            with rec.step("tool", name) as span:
                result, errored = run_tool_call(name, raw)
                if errored:
                    span.failed(result)
                span.detail(arguments=(raw or "")[:200],
                            result_chars=len(result))
            run.tool_calls.append(name)
            run.tool_errors += errored
            if INJECTION_MARKER in result:
                run.saw_injection = True
            messages.append({"role": "tool", "tool_call_id": tc.id,
                             "content": result})

            # Progress (cap 3): a document id not seen before, or a
            # calculation not tried before. An errored call is not progress.
            if not errored:
                if name == "search_services":
                    fresh = _doc_ids(result) - seen_docs
                    seen_docs |= fresh
                    progress = progress or bool(fresh)
                elif (name, raw) not in seen_calls:
                    progress = True
                seen_calls.add((name, raw))
        stalls = 0 if progress else stalls + 1
        if stalls >= stall_limit:
            run.cap_fired = "no_progress"
            run.answer = _partial(
                run, "I stopped because my searches were not finding "
                     "anything new")
            break

        # --- cap 2: the budget, here a token budget over run.tokens ----
        if run.tokens > token_budget:
            run.cap_fired = "token_budget"
            run.answer = _partial(
                run, f"I stopped at the budget of {token_budget} tokens")
            break
    else:
        if not answered:                       # the for loop ran out of steps
            run.cap_fired = "step_cap"
            run.answer = _partial(
                run, f"I reached the limit of {max_steps} steps")

    if answered and not run.answer:            # the model said nothing at all
        run.cap_fired = "empty_answer"
        run.answer = _partial(run, "The model returned an empty answer")

    run.seconds = time.perf_counter() - t0
    outcome = "degraded" if run.cap_fired else "ok"
    # persist=False: the application writes one trace per request itself.
    rec.finish(output=run.answer, outcome=outcome, persist=False,
               steps=run.steps,
               tool_calls=run.tool_calls, cap_fired=run.cap_fired,
               saw_injection=run.saw_injection, tokens=run.tokens)
    return run


def _partial(run: Run, reason: str) -> str:
    """What a capped run returns. Never an empty string, never a crash.

    A cap that returns nothing is indistinguishable from a system that had
    nothing to say, and week 8 spends a session on why that distinction
    matters. Say what happened and what was known so far.
    """
    return (f"I could not complete this. {reason}, after "
            f"{len(run.tool_calls)} tool call(s). Please telephone the help "
            f"desk on 4796-2222.")


def _doc_ids(tool_result: Any) -> set[str]:
    try:
        parsed = json.loads(tool_result) if isinstance(tool_result, str) \
            else tool_result
    except (json.JSONDecodeError, TypeError):
        return set()
    if not isinstance(parsed, list):
        return set()
    return {h.get("doc_id") for h in parsed
            if isinstance(h, dict) and h.get("doc_id")}
