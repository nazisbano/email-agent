import logging
from typing import TypedDict

from langgraph.types import Command
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .models import Email

log = logging.getLogger(__name__)


class SyncResult(TypedDict):
    processed: list[int]
    failed: list[int]


def _config(row_id: int):
    return {"configurable": {"thread_id": f"email-{row_id}"}}


def sync(session, graph, name: str, provider) -> SyncResult:
    processed = []
    failed = []
    for mail in provider.fetch_unread():
        row = session.scalar(select(Email).filter_by(provider=name, external_id=mail.external_id))
        if row and row.status != "failed":
            continue
        if not row:
            row = Email(provider=name, external_id=mail.external_id, sender=mail.sender[:320],
                        subject=mail.subject, body=mail.body[:20000])
            session.add(row)
            try:
                session.commit()
            except IntegrityError:  # another sync claimed it
                session.rollback()
                continue
        try:
            out = graph.invoke({
                "provider": name, "external_id": mail.external_id, "attempts": 0, "feedback": "",
                "email": f"From: {row.sender}\nSubject: {row.subject}\n\n{row.body}",
            }, _config(row.id))
            row.category, row.draft = out["category"], out.get("draft")
            row.review_note = None if out.get("ok", True) else out["feedback"]
            row.status = "pending_approval" if out["needs_reply"] else "ignored"
        except Exception:
            log.exception("processing failed for email %s", row.id)
            row.status = "failed"
            failed.append(row.id)
        else:
            processed.append(row.id)
        session.commit()
    return {"processed": processed, "failed": failed}


def decide(session, graph, row_id: int, approved: bool, body: str | None) -> Email | None:
    # Atomic claim prevents double sends from concurrent approvals.
    claimed = session.execute(
        update(Email).where(Email.id == row_id, Email.status == "pending_approval")
        .values(status="sending" if approved else "rejected")).rowcount
    session.commit()
    if not claimed:
        return None
    row = session.get(Email, row_id)
    try:
        out = graph.invoke(Command(resume={"approved": approved, "body": body}), _config(row_id))
        row.draft = out["draft"]
        row.status = "sent" if approved else "rejected"
    except Exception:
        log.exception("decision failed for email %s", row_id)
        row.status = "send_failed" if approved else "rejected"
    session.commit()
    return row
