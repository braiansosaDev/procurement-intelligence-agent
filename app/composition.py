"""Composition root: wires settings, ERP, tools, model, graph and observability."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncEngine

from app.agent.graph import AgentLimits, build_graph
from app.agent.tools import build_read_tools
from app.application.conversations import ConversationService
from app.application.incidents import IncidentService
from app.application.ports import ErpReader
from app.application.reconciliation_service import ReconciliationService
from app.config import Settings
from app.infrastructure.db.conversation_store import SqlConversationStore
from app.infrastructure.db.erp_repository import SqlErpRepository
from app.infrastructure.db.incident_store import SqlIncidentStore
from app.infrastructure.db.session import create_engine, create_schema, create_session_factory
from app.infrastructure.fault_injection import FaultInjectingErpReader, parse_fault_injection
from app.infrastructure.llm import create_chat_model
from app.infrastructure.observability import LangfuseObservability
from app.infrastructure.policy_store import PolicyStore


@dataclass(frozen=True, slots=True)
class AgentApp:
    graph: CompiledStateGraph
    observability: LangfuseObservability
    settings: Settings
    engine: AsyncEngine
    incidents: IncidentService
    conversations: ConversationService

    async def aclose(self) -> None:
        await self.engine.dispose()
        self.observability.flush()


async def create_agent_app(
    settings: Settings,
    *,
    model: BaseChatModel | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
    today: Callable[[], date] = date.today,
    observability: LangfuseObservability | None = None,
) -> AgentApp:
    chat_model = model if model is not None else create_chat_model(settings)
    faults = parse_fault_injection(settings.fault_injection)  # fail before opening resources
    engine = create_engine(settings.business_db_path)
    await create_schema(engine)  # idempotent: adds the stage 3 tables to existing databases
    session_factory = create_session_factory(engine)
    erp: ErpReader = SqlErpRepository(session_factory)
    if faults:
        erp = FaultInjectingErpReader(erp, faults)
    reconciliation = ReconciliationService(erp)
    incidents = IncidentService(SqlIncidentStore(session_factory))
    tools = build_read_tools(
        erp=erp,
        reconciliation=reconciliation,
        policies=PolicyStore.from_directory(settings.data_dir / "policies"),
        today=today,
    )
    saver = checkpointer or InMemorySaver()
    graph = build_graph(
        model=chat_model,
        read_tools=tools,
        limits=AgentLimits.from_settings(settings),
        reconciliation=reconciliation,
        incidents=incidents,
        checkpointer=saver,
    )
    observability = observability or LangfuseObservability(settings)
    conversations = ConversationService(
        SqlConversationStore(session_factory),
        graph,
        observability,
        settings.recursion_limit,
        incidents,
    )
    return AgentApp(graph, observability, settings, engine, incidents, conversations)
