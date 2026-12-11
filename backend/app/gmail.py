"""Cliente mínimo de Gmail API vía OAuth2 (sin contraseñas)."""
import base64, re
from urllib.parse import urlencode
import httpx
from .config import settings

SCOPES = "openid email https://www.googleapis.com/auth/gmail.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://gmail.googleapis.com/gmail/v1/users/me"


def redirect_uri() -> str:
    return f"{settings.base_url}/api/v1/oauth/google/callback"


def auth_url(state: str) -> str:
    return AUTH_URL + "?" + urlencode({
        "client_id": settings.google_client_id, "redirect_uri": redirect_uri(),
        "response_type": "code", "scope": SCOPES, "access_type": "offline",
        "prompt": "consent", "state": state,
    })


def exchange_code(code: str) -> dict:
    r = httpx.post(TOKEN_URL, data={
        "code": code, "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret,
        "redirect_uri": redirect_uri(), "grant_type": "authorization_code"}, timeout=20)
    r.raise_for_status()
    tok = r.json()
    prof = httpx.get(API + "/profile", headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=20)
    prof.raise_for_status()
    tok["email"] = prof.json()["emailAddress"]
    return tok


def access_token(refresh_token: str) -> str:
    r = httpx.post(TOKEN_URL, data={
        "client_id": settings.google_client_id, "client_secret": settings.google_client_secret,
        "refresh_token": refresh_token, "grant_type": "refresh_token"}, timeout=20)
    r.raise_for_status()
    return r.json()["access_token"]


def _body(payload: dict) -> str:
    out = []
    def walk(p):
        data = p.get("body", {}).get("data")
        if data and p.get("mimeType", "").startswith("text/"):
            txt = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "ignore")
            if p["mimeType"] == "text/html":
                txt = re.sub(r"<(style|script).*?</\1>", " ", txt, flags=re.S | re.I)
                txt = re.sub(r"<[^>]+>", " ", txt)
            out.append(txt)
        for sub in p.get("parts", []):
            walk(sub)
    walk(payload)
    return re.sub(r"\s+", " ", " ".join(out))


def list_messages(refresh_token: str, senders: list, since_epoch: int, limit: int = 8) -> list:
    """Devuelve mensajes recientes del buzón filtrados por remitente."""
    tok = access_token(refresh_token)
    h = {"Authorization": f"Bearer {tok}"}
    q = f"after:{since_epoch}"
    if senders:
        q += " from:(" + " OR ".join(senders) + ")"
    ids = httpx.get(API + "/messages", params={"q": q, "maxResults": limit}, headers=h, timeout=20)
    ids.raise_for_status()
    msgs = []
    for m in ids.json().get("messages", []):
        r = httpx.get(f"{API}/messages/{m['id']}", params={"format": "full"}, headers=h, timeout=20)
        r.raise_for_status()
        j = r.json()
        hd = {x["name"].lower(): x["value"] for x in j["payload"].get("headers", [])}
        msgs.append({"id": j["id"], "from": hd.get("from", ""), "subject": hd.get("subject", ""),
                     "body": _body(j["payload"]), "ts": int(j["internalDate"]) // 1000})
    return msgs
