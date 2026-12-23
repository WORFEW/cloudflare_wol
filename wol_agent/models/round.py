import uuid
from typing import TypedDict


class Round(TypedDict):
    agent_id: str
    round_id: str


def new_round() -> Round:
    return Round(agent_id="agent-001", round_id=str(uuid.uuid4()))
