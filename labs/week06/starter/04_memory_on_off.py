"""Entry 4: the same returning resident, with memory off and with memory on.

    python 04_memory_on_off.py

Not in the starter; written for DECISIONS.md entry 4. One scripted
conversation, two agents on the same model, counted the same way.

  memory off  the agent has no store. It has to ask the resident what the
              issue was and which language they want, and the resident has
              to answer: two resident turns.
  memory on   the agent can call `recall` on a store that already holds two
              facts about this resident. One resident turn.

"Done" means the reply mentions the heater and is written in French. Tokens
are Pydantic AI's usage totals over every model request in the run, so the
tool round trip is counted.
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

from pydantic_ai import Agent

from memory import MemoryStore

from project.models import LARGE, pydantic_ai_model
from project.trace import write_json

MODEL = pydantic_ai_model(LARGE)
SETTINGS = {"temperature": 0.0, "max_tokens": 400, "timeout": 120}
SUBJECT = "A. Muller"

FIRST = (f"Hello, this is {SUBJECT} again. Is there any news on the problem "
         f"I reported last week?")
SECOND = ("It was the broken heater in the meeting room. And please answer "
          "me in French, that is my language.")

BASE = ("You answer residents of a Luxembourg commune for the help desk. "
        "Be short. You do not know the status of any repair, so say it is "
        "being followed up. Answer in the resident's preferred language. "
        "If you do not know what they are referring to or which language "
        "they prefer, ask them.")


def done(reply: str) -> bool:
    text = reply.lower()
    return ("chauffage" in text or "radiateur" in text) and any(
        w in text for w in (" le ", " la ", " votre ", " nous "))


async def memory_off() -> dict:
    agent = Agent(MODEL, system_prompt=BASE, model_settings=SETTINGS)
    r1 = await agent.run(FIRST)
    tokens, requests, turns = r1.usage.total_tokens, r1.usage.requests, 1
    reply, history = r1.output, r1.all_messages()
    if not done(reply):
        r2 = await agent.run(SECOND, message_history=history)
        tokens, requests, turns = (r2.usage.total_tokens + tokens,
                                   r2.usage.requests + requests, 2)
        reply = r2.output
    return {"mode": "memory off", "turns": turns, "requests": requests,
            "tokens": tokens, "done": done(reply), "reply": reply}


async def memory_on(store: MemoryStore) -> dict:
    agent = Agent(MODEL, model_settings=SETTINGS, system_prompt=(
        BASE + " Before asking, call recall for this resident: it returns "
               "what the help desk remembers about them."))

    @agent.tool_plain
    def recall(resident_name: str, what_to_look_for: str,
               k: int = 3) -> list[str]:
        """Return at most k remembered facts about ONE resident. An empty
        list means nothing is remembered: then ask the resident.

        Args:
            resident_name: the resident's name exactly as it appears in the
                message, e.g. "A. Muller". Never a topic.
            what_to_look_for: the topic, e.g. "open problem" or "language".
        """
        # Week 7 finding: with (subject, query) the model swapped them,
        # calling recall(subject="problem report", query="A. Muller"), and
        # the subject boundary correctly returned nothing.
        return store.search(resident_name, what_to_look_for, k)

    r = await agent.run(FIRST)
    return {"mode": "memory on", "turns": 1, "requests": r.usage.requests,
            "tokens": r.usage.total_tokens, "done": done(r.output),
            "reply": r.output}


async def main() -> int:
    store = MemoryStore.load(Path(tempfile.mkdtemp()) / "store.json")
    store.write(SUBJECT, "open_issue",
                "reported a broken heater (chauffage) in the meeting room")
    store.write(SUBJECT, "language", "prefers French")

    rows = [await memory_off(), await memory_on(store)]
    print(f"{'':<12}{'turns':>7}{'requests':>10}{'tokens':>9}{'done':>7}")
    for r in rows:
        print(f"{r['mode']:<12}{r['turns']:>7}{r['requests']:>10}"
              f"{r['tokens']:>9}{str(r['done']):>7}")
    for r in rows:
        print(f"\n{r['mode']} final reply: {r['reply'][:300]}")
    write_json("artifacts/week06_memory_on_off.json",
               {"model": LARGE.name, "rows": rows})
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
