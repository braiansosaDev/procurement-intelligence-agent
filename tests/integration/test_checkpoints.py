from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.infrastructure.checkpoints import delete_checkpoints, open_checkpointer

CONFIG = {"configurable": {"thread_id": "t"}}


class _State(TypedDict):
    n: int


def _build(saver):
    async def add_one(state: _State) -> _State:
        return {"n": state["n"] + 1}

    graph = StateGraph(_State)
    graph.add_node("add_one", add_one)
    graph.add_edge(START, "add_one")
    graph.add_edge("add_one", END)
    return graph.compile(checkpointer=saver)


async def test_checkpoints_survive_reopening(tmp_path):
    path = tmp_path / "cp" / "checkpoints.db"
    async with open_checkpointer(path) as saver:
        await _build(saver).ainvoke({"n": 1}, CONFIG, durability="sync")
    async with open_checkpointer(path) as saver:
        state = await _build(saver).aget_state(CONFIG)
    assert state.values["n"] == 2
    delete_checkpoints(path)
    assert not path.exists()


async def test_delete_checkpoints_is_safe_when_missing(tmp_path):
    delete_checkpoints(tmp_path / "missing.db")
