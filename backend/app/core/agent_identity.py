"""
Agent identity registry — standalone in-memory implementation.

Contract reverse-engineered from callers (evidence):
- AgentCapability(name=..., description=..., skill_level=int)   fb:30-48, line:28-42
- AgentType.SOCIAL                                              base:76
- PlatformType.FACEBOOK / .LINE                                 fb:112, line:86
- identity_manager.get_agent_by_name(name) -> AgentIdentity|None base:68
- identity_manager.create_agent(name=, agent_type=, bio=, capabilities=[]) base:74-79
- identity_manager.add_account(agent_id=, platform=, account_id=,
                               username=, credentials=None[, display_name=]) fb:110-118, line:84-96
- identity_manager.record_task_completion(agent_id, success=bool,
                                          response_time=float)  base:141-143
- AgentIdentity attrs read: agent_id, is_available, completed_tasks,
  success_rate, reputation_score, response_time_avg, accounts,
  agent_name, agent_type.value                                  base:105-109,235-243
"""
import asyncio
import uuid
from dataclasses import dataclass, field
from enum import Enum


class AgentType(str, Enum):
    SOCIAL = "social"
    CONTENT = "content"
    ANALYST = "analyst"


class PlatformType(str, Enum):
    FACEBOOK = "facebook"
    INSTAGRAM = "instagram"
    LINE = "line"
    TIKTOK = "tiktok"


@dataclass
class AgentCapability:
    name: str
    description: str = ""
    skill_level: int = 5


@dataclass
class SocialAccount:
    platform: PlatformType
    account_id: str
    username: str = ""
    display_name: str = ""
    credentials: dict | None = None


@dataclass
class AgentIdentity:
    agent_name: str
    agent_type: AgentType
    bio: str = ""
    capabilities: list[AgentCapability] = field(default_factory=list)
    agent_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    accounts: dict[str, SocialAccount] = field(default_factory=dict)
    completed_tasks: int = 0
    successful_tasks: int = 0
    total_response_time: float = 0.0
    reputation_score: float = 100.0

    @property
    def is_available(self) -> bool:
        return self.reputation_score > 20.0

    @property
    def success_rate(self) -> float:
        return (
            self.successful_tasks / self.completed_tasks if self.completed_tasks else 1.0
        )

    @property
    def response_time_avg(self) -> float:
        return (
            self.total_response_time / self.completed_tasks
            if self.completed_tasks
            else 0.0
        )


class IdentityManager:
    """In-memory registry. Process-local by design — no external deps."""

    def __init__(self) -> None:
        self._agents: dict[str, AgentIdentity] = {}
        self._by_name: dict[str, AgentIdentity] = {}
        self._lock = asyncio.Lock()

    async def get_agent_by_name(self, agent_name: str) -> AgentIdentity | None:
        return self._by_name.get(agent_name)

    async def create_agent(
        self,
        name: str,
        agent_type: AgentType = AgentType.SOCIAL,
        bio: str = "",
        capabilities: list[AgentCapability] | None = None,
    ) -> AgentIdentity:
        async with self._lock:
            existing = self._by_name.get(name)
            if existing is not None:
                return existing
            identity = AgentIdentity(
                agent_name=name, agent_type=agent_type, bio=bio, capabilities=capabilities or []
            )
            self._agents[identity.agent_id] = identity
            self._by_name[name] = identity
            return identity

    async def add_account(
        self,
        agent_id: str,
        platform: PlatformType,
        account_id: str,
        username: str = "",
        display_name: str | None = None,
        credentials: dict | None = None,
    ) -> SocialAccount:
        agent = self._agents.get(agent_id)
        if agent is None:
            raise KeyError(f"unknown agent_id: {agent_id}")
        acct = SocialAccount(
            platform=platform,
            account_id=account_id,
            username=username,
            display_name=display_name or username,
            credentials=credentials,
        )
        agent.accounts[f"{platform.value}:{account_id}"] = acct
        return acct

    async def record_task_completion(
        self, agent_id: str, success: bool, response_time: float = 0.0
    ) -> None:
        agent = self._agents.get(agent_id)
        if agent is None:
            return
        agent.completed_tasks += 1
        if success:
            agent.successful_tasks += 1
        else:
            agent.reputation_score = max(0.0, agent.reputation_score - 2.0)
        agent.total_response_time += max(0.0, response_time)


identity_manager = IdentityManager()
