import base64
from dataclasses import dataclass
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr

import httpx


@dataclass
class Mail:
    external_id: str
    sender: str
    subject: str
    body: str


class Provider:
    def __init__(self, token_url: str, form: dict):
        self.token_url, self.form = token_url, form

    def _call(self, method: str, url: str, headers: dict | None = None, **kw):
        with httpx.Client(timeout=30) as http:
            tok = http.post(self.token_url, data=self.form)
            tok.raise_for_status()
            auth = {"Authorization": f"Bearer {tok.json()['access_token']}"}
            r = http.request(method, url, headers=auth | (headers or {}), **kw)
            r.raise_for_status()
            return r.json() if r.content else {}


class Gmail(Provider):
    base = "https://gmail.googleapis.com/gmail/v1/users/me/messages"

    def __init__(self, s):
        super().__init__("https://oauth2.googleapis.com/token", {
            "grant_type": "refresh_token", "client_id": s.gmail_client_id,
            "client_secret": s.gmail_client_secret, "refresh_token": s.gmail_refresh_token})

    def _raw(self, mid):
        data = self._call("GET", f"{self.base}/{mid}", params={"format": "raw"})
        raw = base64.urlsafe_b64decode(data["raw"] + "==")
        return message_from_bytes(raw, policy=policy.default), data["threadId"]

    def fetch_unread(self, limit=10):
        found = self._call("GET", self.base, params={"q": "is:unread in:inbox", "maxResults": limit})
        mails = []
        for item in found.get("messages", []):
            msg, _ = self._raw(item["id"])
            part = msg.get_body(preferencelist=("plain", "html"))
            mails.append(Mail(item["id"], str(msg["From"]), str(msg["Subject"] or ""),
                              part.get_content() if part else ""))
        return mails

    def reply(self, external_id: str, text: str):
        original, thread = self._raw(external_id)
        out = EmailMessage()
        out["To"] = parseaddr(str(original["Reply-To"] or original["From"]))[1]
        subject = str(original["Subject"] or "")
        out["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
        if mid := original["Message-ID"]:
            out["In-Reply-To"] = str(mid)
            out["References"] = f"{original['References'] or ''} {mid}".strip()
        out.set_content(text)
        raw = base64.urlsafe_b64encode(out.as_bytes()).decode()
        self._call("POST", f"{self.base}/send", json={"raw": raw, "threadId": thread})


class Outlook(Provider):
    base = "https://graph.microsoft.com/v1.0/me"

    def __init__(self, s):
        super().__init__(f"https://login.microsoftonline.com/{s.ms_tenant}/oauth2/v2.0/token", {
            "grant_type": "refresh_token", "client_id": s.ms_client_id,
            "refresh_token": s.ms_refresh_token,
            "scope": "offline_access Mail.Read Mail.Send"})

    def fetch_unread(self, limit=10):
        data = self._call("GET", f"{self.base}/mailFolders/inbox/messages",
                          headers={"Prefer": 'outlook.body-content-type="text"'},
                          params={"$filter": "isRead eq false", "$top": limit,
                                  "$select": "id,subject,from,body"})
        return [Mail(m["id"], m.get("from", {}).get("emailAddress", {}).get("address", ""),
                     m.get("subject") or "", m["body"]["content"]) for m in data["value"]]

    def reply(self, external_id: str, text: str):
        self._call("POST", f"{self.base}/messages/{external_id}/reply", json={"comment": text})


def build_providers(s) -> dict:
    out = {}
    if s.gmail_refresh_token:
        out["gmail"] = Gmail(s)
    if s.ms_refresh_token:
        out["outlook"] = Outlook(s)
    return out
