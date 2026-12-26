import secrets
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from . import email_service
from .email_workflow import build_graph
from .config import get_settings
from .models import Email
from .llm import LLM
from .email_providers import build_providers


class Decision(BaseModel):
    action: Literal["approve", "reject"]
    body: str | None = Field(default=None, max_length=20_000)


def view(e: Email):
    return {k: getattr(e, k) for k in ("id", "provider", "sender", "subject", "body",
                                       "status", "category", "draft", "review_note")}


def create_app(settings=None, llm=None, providers=None, checkpointer=None):
    @asynccontextmanager
    async def lifespan(app):
        s = settings or get_settings()
        engine = create_engine(s.database_url, pool_pre_ping=True)
        pool, saver = None, checkpointer
        try:
            if saver is None:
                from langgraph.checkpoint.postgres import PostgresSaver
                from psycopg.rows import dict_row
                from psycopg_pool import ConnectionPool
                pool = ConnectionPool(s.database_url.replace("+psycopg", ""), kwargs={
                    "autocommit": True, "row_factory": dict_row, "prepare_threshold": 0})
                saver = PostgresSaver(pool)
                saver.setup()
            app.state.api_key, app.state.engine = s.api_key, engine
            app.state.providers = build_providers(s) if providers is None else providers
            app.state.graph = build_graph(llm or LLM(s.llm_models), app.state.providers, saver)
            yield
        finally:
            engine.dispose()
            if pool:
                pool.close()

    app = FastAPI(title="Email Agent", lifespan=lifespan)

    def auth(request: Request, x_api_key: str = Header("")):
        if not secrets.compare_digest(x_api_key.encode(), request.app.state.api_key.encode()):
            raise HTTPException(401, "Invalid API key")

    def db(request: Request):
        with Session(request.app.state.engine) as session:
            yield session

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/health/ready")
    def readiness(request: Request):
        try:
            with request.app.state.engine.connect() as connection:
                connection.execute(select(1))
        except SQLAlchemyError as error:
            raise HTTPException(503, "Database unavailable") from error
        return {"ok": True}

    @app.post("/sync/{name}", dependencies=[Depends(auth)])
    def sync(name: str, request: Request, session: Session = Depends(db)):
        provider = request.app.state.providers.get(name)
        if not provider:
            raise HTTPException(404, "Provider not configured")
        return email_service.sync(session, request.app.state.graph, name, provider)

    @app.get("/emails", dependencies=[Depends(auth)])
    def emails(status: str = "pending_approval", session: Session = Depends(db)):
        q = select(Email).filter_by(status=status).order_by(Email.id).limit(100)
        return [view(e) for e in session.scalars(q)]

    @app.post("/emails/{row_id}/decision", dependencies=[Depends(auth)])
    def decision(row_id: int, d: Decision, request: Request, session: Session = Depends(db)):
        row = email_service.decide(session, request.app.state.graph, row_id,
                                   d.action == "approve", d.body)
        if not row:
            raise HTTPException(409, "Not pending approval")
        if row.status == "send_failed":
            raise HTTPException(
                502,
                "Sending failed or its outcome is uncertain. Check the Sent folder before retrying.",
            )
        return view(row)

    return app


app = create_app()
