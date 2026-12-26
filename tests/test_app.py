import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from app.email_workflow import Draft, Review, Triage
from app.config import Settings
from app.main import create_app
from app.email_providers import Mail


class FakeLLM:
    fail = False

    def ask(self, system, user, schema):
        if self.fail:
            raise RuntimeError("Model unavailable")
        return {Triage: Triage(category="support", needs_reply=True),
                Draft: Draft(body="Hello"),
                Review: Review(ok=True, feedback="")}[schema]


class FakeMail:
    def __init__(self):
        self.sent = []
        self.fail_reply = False

    def fetch_unread(self):
        return [Mail("m1", "a@example.com", "Help", "Please help")]

    def reply(self, external_id, text):
        if self.fail_reply:
            raise RuntimeError("Mail provider unavailable")
        self.sent.append(text)


@pytest.fixture
def env(tmp_path):
    url = f"sqlite:///{(tmp_path / 't.db').as_posix()}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    mail = FakeMail()
    llm = FakeLLM()
    app = create_app(Settings(api_key="k", database_url=url), llm,
                     {"gmail": mail}, InMemorySaver())
    with TestClient(app, headers={"x-api-key": "k"}) as client:
        yield client, mail, llm


def test_approve_sends_once(env):
    client, mail, _ = env
    result = client.post("/sync/gmail").json()
    [row] = result["processed"]
    assert result["failed"] == []
    assert mail.sent == []
    url = f"/emails/{row}/decision"
    res = client.post(url, json={"action": "approve", "body": "Edited"})
    assert res.json()["status"] == "sent"
    assert client.post(url, json={"action": "approve"}).status_code == 409
    assert mail.sent == ["Edited"]


def test_reject_and_dedupe(env):
    client, mail, _ = env
    [row] = client.post("/sync/gmail").json()["processed"]
    client.post(f"/emails/{row}/decision", json={"action": "reject"})
    assert client.post("/sync/gmail").json()["processed"] == []
    assert mail.sent == []


def test_auth(env):
    assert env[0].get("/emails", headers={"x-api-key": "bad"}).status_code == 401


def test_readiness_and_decision_body_limit(env):
    client = env[0]
    assert client.get("/health/ready").json() == {"ok": True}
    response = client.post("/emails/1/decision", json={
        "action": "approve", "body": "x" * 20_001,
    })
    assert response.status_code == 422


def test_sync_reports_model_failures(env):
    client, _, llm = env
    llm.fail = True
    result = client.post("/sync/gmail").json()
    assert result["processed"] == []
    assert len(result["failed"]) == 1
    assert client.get("/emails?status=failed").json()[0]["status"] == "failed"


def test_failed_send_is_not_reported_as_success(env):
    client, mail, _ = env
    [row_id] = client.post("/sync/gmail").json()["processed"]
    mail.fail_reply = True

    response = client.post(
        f"/emails/{row_id}/decision",
        json={"action": "approve", "body": "Hello"},
    )

    assert response.status_code == 502
    assert client.get("/emails?status=send_failed").json()[0]["status"] == "send_failed"
