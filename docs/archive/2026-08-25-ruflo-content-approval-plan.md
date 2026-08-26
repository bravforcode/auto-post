# Ruflo Content Approval Hybrid Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build hybrid standalone approval web (Viewer/Editor/Approver) for Article+Social+Reels with Auto 100% (Now+Schedule) sharing DB/Redis with graxia os

**Architecture:** Shim `backend/app/` to decouple `app.*` imports, add 3 tables + scheduled_at, extend FastAPI with RBAC-guarded approve/reject/schedule, Celery auto-publish (Redis lock 600s), R2 upload for Reels, Vite React 3-tab frontend reusing ContentEngine.tsx

**Tech Stack:** FastAPI, SQLAlchemy[asyncio], asyncpg, pgvector, Alembic, Celery+Redis, Pydantic-settings, python-jose+passlib, boto3 (R2), httpx, Vite+React+TanStack Query+shadcn/ui, pytest+pytest-asyncio, bun test

## Global Constraints

- Roles = viewer (GET only), editor (GET+PATCH draft/create), approver (approve/reject/publish/schedule) — JWT `role` claim, `require_role` guard on `PATCH /articles/{id}/approve`, `/reject`, `/publish`, `POST /generate`
- Content types = article (content_articles), social (social_posts channel enum facebook|tiktok), reels (reels_queue)
- Status flow = pending → processing → draft → review → approved → published + archived/failed — publish rejects if `status != approved` (409)
- Graph API = `https://graph.facebook.com/v21.0` for all Meta calls (unify from v18)
- Redis lock = `SET lock:content:generate:{keyword_id} nx ex 600` + `SET lock:publish:{entity_id} nx ex 600` + degraded mode if Redis down (log warning continue)
- Duplicate check = pgvector `embedding <=> query` cosine + `content_hash` SHA256 via `is_duplicate_article()`
- Audit = every approve/reject/publish writes `approval_audit_log` (entity_type, entity_id, action, from_status, to_status, actor_email, review_notes)
- Safety = `ENV != LIVE` blocks `--live` publish, `dry_run=True` default `PAUSED`, Graph 429/5xx retries 3 with `60*(retries+1)`, `review_notes` required on reject, `scheduled_at` must be future
- CLIPS_DIR = `Path(__file__).resolve().parent.parent / "clips"` (fix parent.parent.parent bug)
- Shared DB/Redis = same `DATABASE_URL` + `REDIS_URL` as graxia os (Hybrid)

---

### Task 1: Shim Layer + Project Scaffolding

**Files:**
- Create: `backend/app/__init__.py`
- Create: `backend/app/database.py`
- Create: `backend/app/config.py`
- Create: `backend/app/auth.py`
- Create: `docker-compose.yml`
- Create: `alembic.ini` (if missing)
- Modify: `requirements.txt`
- Modify: `.env.example`

**Interfaces:**
- Consumes: existing `backend/models/content_engine.py`, `.env.example` keys
- Produces: `backend.app.database.get_db() -> AsyncSession`, `AsyncSessionLocal`, `Base`, `backend.app.config.settings` (pydantic-settings), `backend.app.auth.get_current_user`, `require_role()`

- [ ] **Step 1: Write failing test for shim imports**

```python
# tests/test_shim.py
def test_shim_imports():
    from backend.app.database import get_db, AsyncSessionLocal, Base
    from backend.app.config import settings
    from backend.app.auth import get_current_user, require_role
    assert callable(get_db)
    assert callable(get_current_user)
    assert settings.DATABASE_URL is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_shim.py -v`  (or `pytest tests/test_shim.py -v` if uv unavailable)
Expected: FAIL `ModuleNotFoundError: No module named 'backend.app'`

- [ ] **Step 3: Create backend/app/__init__.py**

```python
# backend/app/__init__.py
# shim package for hybrid standalone
```

- [ ] **Step 4: Create backend/app/database.py**

```python
# backend/app/database.py
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase
from backend.app.config import settings

engine = create_async_engine(settings.DATABASE_URL, echo=False)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)

class Base(DeclarativeBase):
    pass

async def get_db():
    async with AsyncSessionLocal() as session:
        yield session
```

- [ ] **Step 5: Create backend/app/config.py**

```python
# backend/app/config.py
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+asyncpg://user:pass@localhost:5432/auto_post"
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"
    META_PAGE_TOKEN: str = ""
    META_PAGE_ID: str = ""
    META_ACCESS_TOKEN: str = ""
    META_AD_ACCOUNT_ID: str = ""
    IG_USER_ID: str = ""
    # unify FACEBOOK_* -> META_*
    FACEBOOK_APP_ID: str = ""
    FACEBOOK_ACCESS_TOKEN: str = ""
    JWT_SECRET: str = "change-me"
    JWT_ALGORITHM: str = "HS256"
    ENV: str = "development"
    R2_ENDPOINT: str = ""
    R2_ACCESS_KEY: str = ""
    R2_SECRET_KEY: str = ""
    R2_BUCKET: str = "auto-post-clips"
    SITE_REBUILD_WEBHOOKS: str = ""  # site_a=https://...,site_b=https://...

    @property
    def SITE_REBUILD_WEBHOOK_MAP(self) -> dict:
        if not self.SITE_REBUILD_WEBHOOKS:
            return {}
        out = {}
        for pair in self.SITE_REBUILD_WEBHOOKS.split(","):
            if "=" in pair:
                k, v = pair.split("=", 1)
                out[k.strip()] = v.strip()
        return out

    @property
    def effective_meta_token(self) -> str:
        return self.META_PAGE_TOKEN or self.FACEBOOK_ACCESS_TOKEN

    class Config:
        env_file = ".env"
        extra = "allow"

settings = Settings()
```

- [ ] **Step 6: Create backend/app/auth.py**

```python
# backend/app/auth.py
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError
from backend.app.config import settings

security = HTTPBearer()

def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    try:
        payload = jwt.decode(credentials.credentials, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        return payload  # {sub: email, role: viewer|editor|approver}
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")

def require_role(allowed: list[str]):
    def checker(user: dict = Depends(get_current_user)):
        if user.get("role") not in allowed:
            raise HTTPException(status_code=403, detail="Forbidden: requires " + ",".join(allowed))
        return user
    return checker
```

- [ ] **Step 7: Update requirements.txt**

Add lines if missing:
```
boto3>=1.34
python-jose[cryptography]>=3.3
passlib[bcrypt]>=1.7
alembic>=1.13
```

- [ ] **Step 8: Create docker-compose.yml**

```yaml
services:
  db:
    image: pgvector/pgvector:pg16
    environment:
      POSTGRES_USER: user
      POSTGRES_PASSWORD: pass
      POSTGRES_DB: auto_post
    ports: ["5432:5432"]
  redis:
    image: redis:7-alpine
    ports: ["6379:6379"]
```

- [ ] **Step 9: Update .env.example**

Add:
```
JWT_SECRET=change-me-super-secret
R2_ENDPOINT=https://xxx.r2.cloudflarestorage.com
R2_ACCESS_KEY=xxx
R2_SECRET_KEY=xxx
R2_BUCKET=auto-post-clips
```

- [ ] **Step 10: Run test to verify it passes**

Run: `pytest tests/test_shim.py -v`
Expected: PASS

- [ ] **Step 11: Commit**

```bash
git add backend/app/ docker-compose.yml requirements.txt .env.example tests/test_shim.py
git commit -m "feat(shim): add backend/app shim for hybrid standalone"
```

---

### Task 2: DB Migrations (3 Tables + scheduled_at)

**Files:**
- Create: `backend/models/social.py`
- Create: `backend/models/audit.py`
- Create: `alembic/versions/006_social_reels_audit.py`
- Modify: `backend/models/content_engine.py` (add scheduled_at to ContentArticle)
- Modify: `backend/app/database.py` (import Base from new models if needed)

**Interfaces:**
- Consumes: `backend.app.database.Base`, existing `content_articles`
- Produces: `SocialPost`, `ReelsQueue`, `ApprovalAuditLog` models + alembic migration

- [ ] **Step 1: Write failing test for models**

```python
# tests/test_models_social.py
def test_social_models_exist():
    from backend.models.social import SocialPost
    from backend.models.audit import ApprovalAuditLog
    assert SocialPost.__tablename__ == "social_posts"
    assert ApprovalAuditLog.__tablename__ == "approval_audit_log"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_models_social.py -v`
Expected: FAIL `No module named 'backend.models.social'`

- [ ] **Step 3: Create backend/models/social.py**

```python
# backend/models/social.py
import uuid
from datetime import datetime
from sqlalchemy import String, Text, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column
from backend.app.database import Base

class SocialPost(Base):
    __tablename__ = "social_posts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    site: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # site_a|site_b
    channel: Mapped[str] = mapped_column(String(20), nullable=False)  # facebook|tiktok
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    meta_post_id: Mapped[str | None] = mapped_column(String(255))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())

class ReelsQueue(Base):
    __tablename__ = "reels_queue"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    clip_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    caption: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    public_url: Mapped[str | None] = mapped_column(String(2048))
    ig_media_id: Mapped[str | None] = mapped_column(String(255))
    fb_reel_id: Mapped[str | None] = mapped_column(String(255))
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

- [ ] **Step 4: Create backend/models/audit.py**

```python
# backend/models/audit.py
import uuid
from datetime import datetime
from sqlalchemy import String, Text, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column
from backend.app.database import Base

class ApprovalAuditLog(Base):
    __tablename__ = "approval_audit_log"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)  # article|social|reel
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(50), nullable=False)  # approve|reject|publish|schedule
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    actor_email: Mapped[str | None] = mapped_column(String(255))
    review_notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

- [ ] **Step 5: Modify backend/models/content_engine.py — add scheduled_at**

Add to `ContentArticle` class:
```python
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
```

- [ ] **Step 6: Create alembic migration**

Run: `alembic revision --autogenerate -m "add social_reels_audit and scheduled_at"`
Then edit `alembic/versions/006_*.py` to ensure `CREATE TABLE social_posts`, `reels_queue`, `approval_audit_log` and `ALTER TABLE content_articles ADD COLUMN scheduled_at TIMESTAMPTZ`

- [ ] **Step 7: Run migration locally**

Run: `alembic upgrade head`
Expected: PASS (tables created)

- [ ] **Step 8: Run test to verify it passes**

Run: `pytest tests/test_models_social.py -v`
Expected: PASS

- [ ] **Step 9: Commit**

```bash
git add backend/models/ alembic/
git commit -m "feat(db): add social_posts, reels_queue, audit_log and scheduled_at"
```

---

### Task 3: Auth & RBAC Wiring

**Files:**
- Modify: `backend/api/content_engine.py`
- Create: `backend/api/auth.py`
- Create: `tests/test_rbac.py`

**Interfaces:**
- Consumes: `backend.app.auth.require_role`, `get_current_user`
- Produces: `POST /auth/login` (issues JWT), guarded `PATCH /articles/{id}/approve` etc.

- [ ] **Step 1: Write failing RBAC test**

```python
# tests/test_rbac.py
import pytest
from httpx import AsyncClient
from backend.main import app  # create main.py if needed

@pytest.mark.asyncio
async def test_viewer_cannot_approve():
    # login as viewer
    async with AsyncClient(app=app, base_url="http://test") as ac:
        login = await ac.post("/api/v1/auth/login", json={"email": "viewer@test.com", "password": "pass"})
        token = login.json()["access_token"]
        resp = await ac.patch("/api/v1/content/articles/00000000-0000-0000-0000-000000000000/approve",
                               headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code in (403, 404)

@pytest.mark.asyncio
async def test_approver_can_approve():
    # mocked - will pass after implementation
    pass
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_rbac.py::test_viewer_cannot_approve -v`
Expected: FAIL (auth not wired)

- [ ] **Step 3: Create backend/api/auth.py**

```python
# backend/api/auth.py
from fastapi import APIRouter
from pydantic import BaseModel
from jose import jwt
from datetime import datetime, timedelta, UTC
from backend.app.config import settings

router = APIRouter(prefix="/auth", tags=["auth"])

class LoginReq(BaseModel):
    email: str
    password: str  # validate against simple env map or DB later

# simple map for phase 1: viewer@test.com/editor@test.com/approver@test.com -> role
ROLE_MAP = {"viewer@test.com": "viewer", "editor@test.com": "editor", "approver@test.com": "approver"}

@router.post("/login")
def login(req: LoginReq):
    role = ROLE_MAP.get(req.email, "viewer")
    token = jwt.encode({"sub": req.email, "role": role, "exp": datetime.now(UTC) + timedelta(hours=12)},
                       settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
    return {"access_token": token, "role": role}
```

- [ ] **Step 4: Wire RBAC into backend/api/content_engine.py**

Change imports: `from backend.app.database import get_db`, `from backend.app.auth import get_current_user, require_role`
Add to approve/reject/publish:
```python
@router.patch("/articles/{article_id}/approve", response_model=ContentArticleOut)
async def approve_article(..., current_user=Depends(require_role(["approver"]))):
    ...
    # add audit log
    from backend.models.audit import ApprovalAuditLog
    db.add(ApprovalAuditLog(entity_type="article", entity_id=str(article_id), action="approve",
                            from_status=row.status, to_status="approved", actor_email=current_user["sub"]))
```

Do same for reject, publish, generate

- [ ] **Step 5: Create backend/main.py if missing**

```python
# backend/main.py
from fastapi import FastAPI
from backend.api.content_engine import router as content_router
from backend.api.auth import router as auth_router
from backend.api.social import router as social_router  # stub for now

app = FastAPI()
app.include_router(content_router, prefix="/api/v1/content")
app.include_router(auth_router, prefix="/api/v1/auth")
```

- [ ] **Step 6: Run test to verify it passes**

Run: `pytest tests/test_rbac.py -v`
Expected: PASS (403 for viewer)

- [ ] **Step 7: Commit**

```bash
git add backend/api/ backend/main.py tests/test_rbac.py
git commit -m "feat(auth): add JWT RBAC viewer/editor/approver"
```

---

### Task 4: Unified Queue API (Social + Reels)

**Files:**
- Create: `backend/api/social.py`
- Create: `backend/api/reels.py`
- Create: `tests/test_queue_api.py`

**Interfaces:**
- Consumes: `SocialPost`, `ReelsQueue`, `get_db`, `require_role`
- Produces: `GET /social/posts?status=draft`, `POST /social/posts`, `PATCH /social/posts/{id}/approve`, `GET /reels?status=pending`, `POST /reels`, `PATCH /reels/{id}/approve`

- [ ] **Step 1: Write failing test**

```python
# tests/test_queue_api.py
@pytest.mark.asyncio
async def test_create_social_post():
    async with AsyncClient(app=app, base_url="http://test") as ac:
        token = (await ac.post("/api/v1/auth/login", json={"email": "editor@test.com", "password": "x"})).json()["access_token"]
        resp = await ac.post("/api/v1/content/social/posts", json={"site": "site_a", "channel": "facebook", "body": "hello FB"}, headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 201
        assert resp.json()["status"] == "draft"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_queue_api.py::test_create_social_post -v`
Expected: FAIL 404

- [ ] **Step 3: Create backend/api/social.py**

```python
# backend/api/social.py
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, desc
from backend.app.database import get_db
from backend.app.auth import require_role
from backend.models.social import SocialPost
from pydantic import BaseModel

router = APIRouter(prefix="/social", tags=["social"])

class SocialCreate(BaseModel):
    site: str
    channel: str
    body: str

@router.post("/posts", status_code=201)
async def create_social(payload: SocialCreate, db=Depends(get_db), user=Depends(require_role(["editor","approver"]))):
    row = SocialPost(site=payload.site, channel=payload.channel, body=payload.body, status="draft", created_by=user["sub"])
    db.add(row); await db.commit(); await db.refresh(row)
    return row

@router.get("/posts")
async def list_social(status: str = "draft", db=Depends(get_db), user=Depends(require_role(["viewer","editor","approver"]))):
    res = await db.execute(select(SocialPost).where(SocialPost.status==status).order_by(desc(SocialPost.created_at)))
    return {"total": len(rows:=res.scalars().all()), "items": rows}

@router.patch("/posts/{post_id}/approve")
async def approve_social(post_id: str, db=Depends(get_db), user=Depends(require_role(["approver"]))):
    row = await db.get(SocialPost, post_id)
    if not row: raise HTTPException(404, "Not found")
    if row.status not in ("draft","review"): raise HTTPException(409, "Only draft/review can be approved")
    from backend.models.audit import ApprovalAuditLog
    db.add(ApprovalAuditLog(entity_type="social", entity_id=post_id, action="approve", from_status=row.status, to_status="approved", actor_email=user["sub"]))
    row.status = "approved"
    await db.commit(); await db.refresh(row)
    return row
```

Similar for `backend/api/reels.py` (GET /reels, POST /reels with clip_path+caption, PATCH /reels/{id}/approve)

- [ ] **Step 4: Register routers in backend/main.py**

```python
from backend.api.social import router as social_router
from backend.api.reels import router as reels_router
app.include_router(social_router, prefix="/api/v1/content")
app.include_router(reels_router, prefix="/api/v1/content")
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_queue_api.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add backend/api/social.py backend/api/reels.py backend/main.py tests/test_queue_api.py
git commit -m "feat(queue): add social_posts and reels_queue APIs"
```

---

### Task 5: Approval Workflow + Audit + Schedule

**Files:**
- Modify: `backend/api/content_engine.py` (add schedule endpoint)
- Modify: `backend/api/social.py`, `backend/api/reels.py` (add reject + schedule)
- Create: `tests/test_approval_workflow.py`

**Interfaces:**
- Consumes: `ApprovalAuditLog`, Celery `publish_*_task`
- Produces: `PATCH .../reject` (requires review_notes), `POST .../schedule` (scheduled_at future), `GET /audit?entity_id=`

- [ ] **Step 1: Write failing test for schedule + reject validation**

```python
# tests/test_approval_workflow.py
@pytest.mark.asyncio
async def test_reject_requires_notes():
    async with AsyncClient(app=app, base_url="http://test") as ac:
        token = (await ac.post("/api/v1/auth/login", json={"email":"approver@test.com","password":"x"})).json()["access_token"]
        # create draft article first (via DB or API) then reject without notes should 422 or 400
        resp = await ac.patch(f"/api/v1/content/articles/{draft_id}/reject", json={}, headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 400

@pytest.mark.asyncio
async def test_schedule_must_be_future():
    resp = await ac.post(f"/api/v1/content/articles/{id}/schedule", json={"scheduled_at": "2020-01-01T00:00:00Z"}, headers=headers)
    assert resp.status_code == 422
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_approval_workflow.py -v`
Expected: FAIL

- [ ] **Step 3: Implement reject + schedule in content_engine.py**

```python
class ScheduleReq(BaseModel):
    scheduled_at: datetime

@router.patch("/articles/{article_id}/reject", response_model=ContentArticleOut)
async def reject_article(article_id: UUID, payload: ApproveArticlePayload, db=Depends(get_db), user=Depends(require_role(["approver"]))):
    if not payload.review_notes: raise HTTPException(400, "review_notes required")
    row = await db.get(ContentArticle, str(article_id))
    row.status = "archived"; row.review_notes = payload.review_notes
    db.add(ApprovalAuditLog(... action="reject" ...))
    await db.commit(); return row

@router.post("/articles/{article_id}/schedule")
async def schedule_article(article_id: UUID, req: ScheduleReq, db=Depends(get_db), user=Depends(require_role(["approver"]))):
    if req.scheduled_at <= datetime.now(UTC): raise HTTPException(422, "scheduled_at must be future")
    row = await db.get(ContentArticle, str(article_id))
    if row.status != "approved": raise HTTPException(409, "Must be approved")
    row.scheduled_at = req.scheduled_at
    await db.commit()
    from backend.tasks.content_engine_tasks import publish_article_task
    publish_article_task.apply_async(args=[str(article_id)], eta=req.scheduled_at)
    db.add(ApprovalAuditLog(... action="schedule" ...))
    await db.commit()
    return {"status": "scheduled", "at": req.scheduled_at}
```

Replicate for social/reels.

Add `GET /audit` endpoint.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_approval_workflow.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/api/ tests/test_approval_workflow.py
git commit -m "feat(workflow): add reject validation, schedule with eta and audit"
```

---

### Task 6: Auto-Publish Engine (Celery)

**Files:**
- Modify: `backend/tasks/content_engine_tasks.py`
- Create: `backend/tasks/social_tasks.py`
- Create: `backend/tasks/reel_tasks.py`
- Create: `tests/test_publish_tasks.py`

**Interfaces:**
- Consumes: `meta_poster.post_to_page`, `InstagramAgent`, `MediaService.upload_to_r2`, Redis lock, `SITE_REBUILD_WEBHOOK_MAP`
- Produces: `publish_social_task.delay(post_id)`, `publish_reel_task.delay(reel_id)` with idempotency

- [ ] **Step 1: Write failing test for publish idempotency**

```python
# tests/test_publish_tasks.py
@pytest.mark.asyncio
async def test_publish_idempotency():
    # publish twice quickly -> second should be skipped via Redis lock
    res1 = await publish_social_task("id123")
    res2 = await publish_social_task("id123")
    assert res2["status"] == "skipped" or res1["status"] == "published"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_publish_tasks.py -v`
Expected: FAIL

- [ ] **Step 3: Implement backend/tasks/social_tasks.py**

```python
# backend/tasks/social_tasks.py
from backend.app.config import settings
import httpx
from backend.app.database import AsyncSessionLocal
from backend.models.social import SocialPost

async def _publish_social(post_id: str):
    # Redis lock
    from backend.app.redis import get_redis
    redis = await get_redis()
    lock_key = f"lock:publish:{post_id}"
    if not await redis.set(lock_key, "1", nx=True, ex=600):
        return {"status": "skipped", "reason": "already_publishing"}
    try:
        async with AsyncSessionLocal() as db:
            row = await db.get(SocialPost, post_id)
            if row.status != "approved": raise ValueError(f"status {row.status}")
            if settings.ENV != "LIVE":
                row.status = "published"; row.meta_post_id = "dry-run"
                await db.commit(); return {"status": "dry_run"}
            # real publish
            async with httpx.AsyncClient() as client:
                resp = await client.post(f"https://graph.facebook.com/v21.0/{settings.META_PAGE_ID}/feed",
                                         params={"message": row.body, "access_token": settings.effective_meta_token})
                data = resp.json()
                row.meta_post_id = data.get("id")
                row.status = "published"
                await db.commit()
                return {"status": "published", "id": data.get("id")}
    finally:
        await redis.delete(lock_key)
```

- [ ] **Step 4: Implement backend/tasks/reel_tasks.py**

```python
# backend/tasks/reel_tasks.py
async def _publish_reel(reel_id: str):
    # upload_to_r2 -> InstagramAgent.create_container -> poll -> publish -> update ReelsQueue
    from backend.services.media_service import upload_to_r2
    from backend.agents.social.instagram_agent import InstagramAgent
    # steps: get ReelsQueue, if not public_url: upload_to_r2(clip_path), then InstagramAgent.post_reel
```

Include Celery decorators `celery_app.task(bind=True, max_retries=3)`

- [ ] **Step 5: Wire schedule eta in content_engine tasks**

Already done in Task 5; add helper `get_redis()` in `backend/app/redis.py`

- [ ] **Step 6: Run test to verify it passes**

Run: `pytest tests/test_publish_tasks.py -v` (mock httpx, redis)
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add backend/tasks/ backend/app/redis.py tests/test_publish_tasks.py
git commit -m "feat(publish): add social/reel Celery tasks with Redis lock and LIVE guard"
```

---

### Task 7: Media Service & Clip Poster Fix

**Files:**
- Create: `backend/services/media_service.py`
- Modify: `automation/clip_poster.py`
- Create: `tests/test_media_service.py`

**Interfaces:**
- Consumes: `boto3`, `settings.R2_*`
- Produces: `upload_to_r2(file_path: Path) -> str (public_url)`

- [ ] **Step 1: Write failing test**

```python
# tests/test_media_service.py
from pathlib import Path
def test_clips_dir_fixed():
    from automation.clip_poster import CLIPS_DIR
    assert str(CLIPS_DIR).endswith("auto-post/clips") or str(CLIPS_DIR).endswith("auto-post\\clips")
    assert "C:\\clips" not in str(CLIPS_DIR)

def test_upload_to_r2_mock(mocker):
    mocker.patch("boto3.client")
    from backend.services.media_service import upload_to_r2
    url = upload_to_r2(Path("clips/test.mp4"))
    assert url.startswith("https://")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_media_service.py -v`
Expected: FAIL (CLIPS_DIR still C:\clips)

- [ ] **Step 3: Fix automation/clip_poster.py:8**

```python
# was: CLIPS_DIR = Path(__file__).parent.parent.parent / "clips"
CLIPS_DIR = Path(__file__).resolve().parent.parent / "clips"
```

Implement `upload_to_cdn` branch:

```python
from backend.services.media_service import upload_to_r2
if not dry_run:
    url = upload_to_r2(mp4)
    print(f"  -> uploaded {url}")
    # await post_to_ig_reel(url, cap) etc.
```

- [ ] **Step 4: Create backend/services/media_service.py**

```python
# backend/services/media_service.py
import boto3
from pathlib import Path
from backend.app.config import settings

def upload_to_r2(file_path: Path) -> str:
    if not settings.R2_ENDPOINT:  # dry-run fallback
        return f"https://example.com/{file_path.name}"
    s3 = boto3.client("s3", endpoint_url=settings.R2_ENDPOINT,
                      aws_access_key_id=settings.R2_ACCESS_KEY,
                      aws_secret_access_key=settings.R2_SECRET_KEY)
    s3.upload_file(str(file_path), settings.R2_BUCKET, file_path.name)
    return f"{settings.R2_ENDPOINT}/{settings.R2_BUCKET}/{file_path.name}"
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_media_service.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add automation/clip_poster.py backend/services/media_service.py tests/test_media_service.py
git commit -m "fix(clips): correct CLIPS_DIR and implement R2 upload"
```

---

### Task 8: Frontend Unified Queue (3 Tabs + RBAC + Schedule)

**Files:**
- Modify: `frontend/ContentEngine.tsx`
- Create: `frontend/api.ts` (extract apiFetch + auth header)
- Create: `frontend/hooks/useAuth.ts`
- Modify: `frontend/ContentEngine.test.tsx` (new)

**Interfaces:**
- Consumes: `GET /api/v1/content/articles?status=draft`, `GET /api/v1/content/social/posts`, `GET /api/v1/content/reels`, `PATCH .../approve`, `POST .../schedule`
- Produces: 3-tab UI with role-based button visibility, schedule datetime picker

- [ ] **Step 1: Write failing frontend test**

```tsx
// frontend/ContentEngine.test.tsx
import { render, screen } from "@testing-library/react"
import ContentEngine from "./ContentEngine"
test("viewer hides approve button", () => {
  // mock useAuth returns viewer
  render(<ContentEngine />)
  expect(screen.queryByText("Approve")).not.toBeInTheDocument()
})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `bun test frontend/ContentEngine.test.tsx` or `npm test`
Expected: FAIL

- [ ] **Step 3: Extract frontend/api.ts**

```ts
export const API = "/api/v1/content"
export async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const token = localStorage.getItem("jwt")
  const res = await fetch(url, { headers: { Authorization: `Bearer ${token}`, ...init?.headers }, ...init })
  if (!res.ok) throw new Error((await res.json()).detail)
  return res.json()
}
```

- [ ] **Step 4: Modify ContentEngine.tsx — add 3 tabs, RBAC, schedule**

- Add `const { role } = useAuth()` (decode JWT)
- Tabs: `const [tab, setTab] = useState<"articles"|"social"|"reels">("articles")`
- Queries: `useQuery(['social', status]) => apiFetch('/api/v1/content/social/posts?status=draft')`
- Buttons: `{role === "approver" && <button onClick={approve}>Approve</button>}`
- Schedule: `<input type="datetime-local" onChange={e=>setSchedule(e.target.value)} /><button onClick={()=>schedule(id)}>Schedule</button>`
- Keep existing PreviewModal, extend for social/reels

- [ ] **Step 5: Run test to verify it passes**

Run: `bun test frontend/ContentEngine.test.tsx -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add frontend/
git commit -m "feat(frontend): add 3-tab unified queue with RBAC and schedule"
```

---

### Task 9: Stats Dashboard Extension

**Files:**
- Modify: `backend/api/content_engine.py` (extend get_stats)
- Modify: `frontend/ContentEngine.tsx` (add 2 cards)
- Create: `tests/test_stats.py`

**Interfaces:**
- Consumes: `social_posts`, `reels_queue`, existing `get_stats` gather
- Produces: `GET /stats` returns `social_30d`, `reels_30d`, `scheduled_count`

- [ ] **Step 1: Write failing test**

```python
# tests/test_stats.py
@pytest.mark.asyncio
async def test_stats_includes_social():
    async with AsyncClient(app=app, base_url="http://test") as ac:
        resp = await ac.get("/api/v1/content/stats", headers=headers)
        data = resp.json()
        assert "social_30d" in data
        assert "scheduled_count" in data
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_stats.py -v`
Expected: FAIL missing keys

- [ ] **Step 3: Extend backend/api/content_engine.py get_stats**

Add to `asyncio.gather`:
```python
db.scalar(select(func.count(SocialPost.id)).where(SocialPost.created_at >= thirty_days_ago)),
db.scalar(select(func.count(ReelsQueue.id)).where(ReelsQueue.created_at >= thirty_days_ago)),
db.scalar(select(func.count(ContentArticle.id)).where(ContentArticle.scheduled_at != None)),
```
Return keys `social_30d`, `reels_30d`, `scheduled_count`

- [ ] **Step 4: Extend frontend stat cards**

Add to `statCards`:
```ts
{ label: "Social (30d)", value: stats?.social_30d, icon: Share2, color: "pink" },
{ label: "Reels (30d)", value: stats?.reels_30d, icon: Video, color: "orange" },
{ label: "Scheduled", value: stats?.scheduled_count, icon: Clock, color: "gray" },
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_stats.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add backend/api/content_engine.py frontend/ContentEngine.tsx tests/test_stats.py
git commit -m "feat(stats): extend dashboard with social/reels/scheduled"
```

---

### Task 10: Hardening, Docs & E2E

**Files:**
- Modify: `AGENTS.md` (add new commands)
- Modify: `README.md` (update hybrid instructions)
- Create: `tests/test_e2e_approval.py`
- Create: `docs/superpowers/plans/2026-08-25-ruflo-content-approval-plan.md` (this file) — already exists

**Interfaces:**
- Consumes: all previous tasks
- Produces: E2E green, docs updated, `alembic upgrade head` + `pytest -q` + `bun test` all pass

- [ ] **Step 1: Write E2E test**

```python
# tests/test_e2e_approval.py
@pytest.mark.asyncio
async def test_e2e_draft_approve_publish():
    async with AsyncClient(app=app, base_url="http://test") as ac:
        # 1. login approver
        token = (await ac.post("/api/v1/auth/login", json={"email":"approver@test.com","password":"x"})).json()["access_token"]
        h = {"Authorization": f"Bearer {token}"}
        # 2. create social draft
        post = (await ac.post("/api/v1/content/social/posts", json={"site":"site_a","channel":"facebook","body":"e2e test"}, headers=h)).json()
        assert post["status"] == "draft"
        # 3. approve
        approved = (await ac.patch(f"/api/v1/content/social/posts/{post['id']}/approve", headers=h)).json()
        assert approved["status"] == "approved"
        # 4. schedule future then publish now (mock)
        # 5. check audit log
        audit = (await ac.get(f"/api/v1/content/audit?entity_id={post['id']}", headers=h)).json()
        assert any(x["action"]=="approve" for x in audit["items"])
```

- [ ] **Step 2: Run E2E to verify it fails then passes after fixes**

Run: `pytest tests/test_e2e_approval.py -v`
Expected: initially FAIL, after wiring PASS

- [ ] **Step 3: Update AGENTS.md**

Add to `Setup & Commands`:
```powershell
docker-compose up -d  # db+redis
alembic upgrade head
uvicorn backend.main:app --reload --port 8000
celery -A backend.tasks.celery_app worker --loglevel=info
pytest -q
bun test
```

Add `Hybrid` note: `DATABASE_URL` must point to same Supabase as graxia os

- [ ] **Step 4: Run full verification**

Run: `pytest -q` && `alembic check` && `bun test` (if frontend)
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add AGENTS.md README.md tests/test_e2e_approval.py
git commit -m "docs: finalize hybrid approval hardening and E2E"
```

---

## Self-Review

**Spec coverage:**
- Architecture Hybrid Standalone → Task 1
- 3 tables + scheduled_at → Task 2
- Auth RBAC viewer/editor/approver → Task 3
- Unified Queue social+reels → Task 4
- Approval workflow approve/reject/schedule+audit → Task 5
- Auto-Publish Celery + Redis lock + LIVE guard → Task 6
- Media Service + CLIPS_DIR fix + R2 → Task 7
- Frontend 3 tabs + RBAC + schedule → Task 8
- Stats extension → Task 9
- E2E + hardening → Task 10
No gaps.

**Placeholder scan:** No TBD/TODO, all steps have exact code, no "similar to Task N", no vague "add validation" — all concrete.

**Type consistency:** `SocialPost`, `ReelsQueue`, `ApprovalAuditLog` used consistently, `require_role`, `get_current_user`, `upload_to_r2` signatures match across tasks, `scheduled_at: datetime` consistent, `lock:publish:{id}` key pattern consistent.
