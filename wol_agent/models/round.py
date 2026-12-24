import uuid
from typing import TypedDict


class Round(TypedDict):
    agent_id: str
    round_id: str


def create_round() -> Round:
    """
    创建本轮同步的标识
    :return: 包含固定的 agent_id 和本轮唯一的 round_id 的字典
    """
    return Round(agent_id="agent-001", round_id=str(uuid.uuid4()))
