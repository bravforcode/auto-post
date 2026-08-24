"""In-memory message bus — contract: message_bus.publish(topic_str, AgentMessage);
AgentMessage(sender=, topic=, content=dict[, receiver=])  (base_social_agent.py:179-218).
Process-local ring buffer; cross-process bus requires graxia os infra.
"""
from collections import deque
from dataclasses import dataclass, field


@dataclass
class AgentMessage:
    sender: str
    topic: str
    content: dict = field(default_factory=dict)
    receiver: str | None = None


class MessageBus:
    def __init__(self, maxlen: int = 1000) -> None:
        self._history: deque[AgentMessage] = deque(maxlen=maxlen)

    async def publish(self, topic: str, message: AgentMessage) -> None:
        if not isinstance(message, AgentMessage):
            raise TypeError(f"expected AgentMessage, got {type(message)!r}")
        self._history.append(message)

    def recent(self, n: int = 20) -> list[AgentMessage]:
        return list(self._history)[-n:]


message_bus = MessageBus()
