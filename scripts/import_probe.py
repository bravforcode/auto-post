import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

mods = [
    "backend.app.config",
    "backend.app.database",
    "backend.app.auth",
    "backend.app.core.agent_identity",
    "backend.app.core.llm",
    "backend.app.core.enhanced_message_bus",
    "backend.app.core.redis",
    "backend.app.ai.client",
    "backend.app.ai.models",
    "backend.app.integrations.obsidian",
    "backend.app.scrapers.facebook",
    "backend.app.services.vector_search",
    "backend.app.tasks.base",
    "backend.app.tasks.queues",
    "backend.app.tasks.celery_app",
    "backend.models.user",
    "backend.models.opportunity",
    "backend.models.content_engine",
    "backend.models.schemas_content_engine",
    "backend.content_engine_service",
    "backend.api.content_engine",
    "backend.tasks.content_engine_tasks",
    "backend.agents.social.base_social_agent",
    "backend.agents.social.facebook_agent",
    "backend.agents.social.line_agent",
    "backend.services.media_service",
    "backend.main",
]
for m in mods:
    t0 = time.time()
    print(f"importing {m} ...", flush=True)
    __import__(m)
    print(f"OK {m} ({time.time() - t0:.2f}s)", flush=True)
print("ALL_IMPORTS_OK", flush=True)
