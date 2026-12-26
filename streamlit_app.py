import os
from pathlib import Path

import httpx
import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

API_URL = os.getenv("EMAIL_AGENT_API_URL", "http://localhost:8000").rstrip("/")
API_KEY = os.getenv("API_KEY", "").strip()

st.set_page_config(page_title="AI Email Triage and Reply Assistant", layout="wide")
st.title("AI Email Triage and Reply Assistant")
st.caption("Review AI-generated email drafts. Nothing is sent until you approve it.")

with st.sidebar:
    st.header("Email sync")
    st.caption(f"API: {API_URL}")
    st.caption("The API key is loaded from .env and is not shown here.")


def api_request(method: str, path: str, **kwargs) -> httpx.Response:
    return httpx.request(
        method,
        f"{API_URL}{path}",
        headers={"x-api-key": API_KEY},
        timeout=180,
        **kwargs,
    )


def show_api_error(action: str, error: httpx.HTTPStatusError | httpx.RequestError) -> None:
    if isinstance(error, httpx.HTTPStatusError):
        detail = error.response.text[:500]
        st.error(f"{action} failed (HTTP {error.response.status_code}): {detail}")
    else:
        st.error(f"{action} failed: {error}")


if not API_KEY:
    st.error("API_KEY is missing. Set it in .env, then restart Streamlit.")
    st.stop()

with st.sidebar:
    for provider in ("gmail", "outlook"):
        if st.button(f"Sync {provider.title()}", use_container_width=True):
            with st.spinner(f"Syncing {provider.title()}..."):
                try:
                    response = api_request("POST", f"/sync/{provider}")
                    response.raise_for_status()
                except (httpx.HTTPStatusError, httpx.RequestError) as error:
                    show_api_error(f"{provider.title()} sync", error)
                else:
                    st.session_state["sync_result"] = response.json()
                    st.rerun()

sync_result = st.session_state.pop("sync_result", None)
if sync_result is not None:
    processed = sync_result["processed"]
    failed = sync_result["failed"]
    st.success(f"Processed {len(processed)} email(s).")
    if failed:
        st.warning(
            f"Could not process email IDs {', '.join(map(str, failed))}. "
            "Check the API terminal logs for details."
        )

action_notice = st.session_state.pop("action_notice", None)
if action_notice:
    st.success(action_notice)

st.subheader("Pending approval")

try:
    response = api_request("GET", "/emails")
    response.raise_for_status()
    emails = response.json()
except (httpx.HTTPStatusError, httpx.RequestError) as error:
    show_api_error("Loading pending emails", error)
    st.stop()

if not emails:
    st.info("No emails are waiting for approval. Sync a provider to check for unread mail.")
else:
    st.caption(f"{len(emails)} email(s) waiting for review")

for email in emails:
    email_id = email["id"]
    with st.expander(f"Email #{email_id}", expanded=len(emails) == 1):
        st.write("**Subject**")
        st.text(email.get("subject") or "(no subject)")
        st.write("**From**")
        st.text(email.get("sender") or "(unknown sender)")
        st.write("**Category**")
        st.text(email.get("category") or "Uncategorized")
        if email.get("review_note"):
            st.warning(email["review_note"])

        with st.expander("Original email"):
            st.text(email.get("body") or "")

        draft = st.text_area(
            "Reply draft (you can edit before approving)",
            value=email.get("draft") or "",
            height=180,
            key=f"draft_{email_id}",
        )
        st.warning("Approving sends this reply from the connected mailbox.")
        approve_col, reject_col = st.columns(2)
        with approve_col:
            if st.button("Approve and send", type="primary", key=f"approve_{email_id}"):
                try:
                    response = api_request(
                        "POST",
                        f"/emails/{email_id}/decision",
                        json={"action": "approve", "body": draft},
                    )
                    response.raise_for_status()
                except (httpx.HTTPStatusError, httpx.RequestError) as error:
                    show_api_error("Sending approved reply", error)
                else:
                    st.session_state["action_notice"] = "Reply sent."
                    st.rerun()
        with reject_col:
            if st.button("Reject draft", key=f"reject_{email_id}"):
                try:
                    response = api_request(
                        "POST",
                        f"/emails/{email_id}/decision",
                        json={"action": "reject"},
                    )
                    response.raise_for_status()
                except (httpx.HTTPStatusError, httpx.RequestError) as error:
                    show_api_error("Rejecting draft", error)
                else:
                    st.session_state["action_notice"] = "Draft rejected."
                    st.rerun()
