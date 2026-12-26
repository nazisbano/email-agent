"""python scripts/get_oauth_token.py gmail client_secret.json
   python scripts/get_oauth_token.py outlook <client_id> [tenant]"""
import sys
import time
import httpx

if sys.argv[1] == "gmail":
    from google_auth_oauthlib.flow import InstalledAppFlow
    scope = "https://www.googleapis.com/auth/gmail."
    flow = InstalledAppFlow.from_client_secrets_file(sys.argv[2], [scope + "readonly", scope + "send"])
    print("GMAIL_REFRESH_TOKEN=" + flow.run_local_server(port=0).refresh_token)
else:
    cid = sys.argv[2]
    tenant = sys.argv[3] if len(sys.argv) > 3 else "consumers"
    base = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0"
    d = httpx.post(f"{base}/devicecode", data={
        "client_id": cid, "scope": "offline_access Mail.Read Mail.Send"}).json()
    print(d["message"])
    while True:
        time.sleep(d["interval"])
        t = httpx.post(f"{base}/token", data={
            "client_id": cid, "device_code": d["device_code"],
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code"}).json()
        if "refresh_token" in t:
            print("MS_REFRESH_TOKEN=" + t["refresh_token"])
            break
        if t.get("error") != "authorization_pending":
            sys.exit(str(t))
