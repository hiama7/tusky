"""Write, check, and if the check fails, write once more with the reasons (LangGraph).

Every kind of analysis runs through this one workflow.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypedDict

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from ..ai.writer import Writer

MAX_ATTEMPTS = 2

Check = Callable[[BaseModel], list[str]]


class State(TypedDict):
    answer: BaseModel | None
    problems: list[str]
    attempts: int
    input_tokens: int | None
    output_tokens: int | None


class Outcome(TypedDict):
    answer: BaseModel | None  # None when it never passed the checks
    problems: list[str]
    attempts: int
    input_tokens: int | None
    output_tokens: int | None


def _add(total: int | None, more: int | None) -> int | None:
    return total if more is None else (total or 0) + more


def run(writer: Writer, schema: type[BaseModel], instructions: str, material: str, check: Check) -> Outcome:
    def write(state: State) -> dict:
        messages: list[BaseMessage] = [SystemMessage(instructions), HumanMessage(material)]
        if state["problems"]:
            messages.append(HumanMessage("Your last answer was rejected. Write it again and fix this:\n- " + "\n- ".join(state["problems"])))
        answer, used_in, used_out = writer(messages, schema)
        return {
            "answer": answer, "attempts": state["attempts"] + 1,
            "input_tokens": _add(state["input_tokens"], used_in), "output_tokens": _add(state["output_tokens"], used_out),
        }

    def verify(state: State) -> dict:
        answer = state["answer"]
        return {"problems": ["The reply did not have the required structure."] if answer is None else check(answer)}

    def next_step(state: State) -> str:
        return "write" if state["problems"] and state["attempts"] < MAX_ATTEMPTS else END

    graph = StateGraph(State)
    graph.add_node("write", write)
    graph.add_node("check", verify)
    graph.add_edge(START, "write")
    graph.add_edge("write", "check")
    graph.add_conditional_edges("check", next_step, ["write", END])
    final = graph.compile().invoke({"answer": None, "problems": [], "attempts": 0, "input_tokens": None, "output_tokens": None})
    return Outcome(
        answer=None if final["problems"] else final["answer"], problems=final["problems"], attempts=final["attempts"],
        input_tokens=final["input_tokens"], output_tokens=final["output_tokens"],
    )
