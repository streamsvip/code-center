"""Motor de lectura: busca el código de una solicitud en el buzón autorizado."""
import json, re, time, logging
import httpx
from sqlalchemy.exc import IntegrityError
from . import gmail
from .db import CodeRequest, Mailbox, Service, SessionLocal, UsedMessage, ApiKey, audit, now
from .security import decrypt, encrypt, sign_webhook
from .config import settings
from datetime import timedelta, timezone

log = logging.getLogger("engine")
DEFAULT_PATTERN = r"(?<![\d.])(\d{4,8})(?![\d.])"
FINAL = {"delivered", "expired", "failed", "cancelled"}


def extract_code(service: Service, msg: dict) -> str | None:
    frm = msg["from"].lower()
    if service.senders and not any(s.lower() in frm for s in service.senders):
        return None
    text = f"{msg['subject']} \n {msg['body']}"
    if service.keywords and not any(k.lower() in text.lower() for k in service.keywords):
        return None
    m = re.search(service.pattern or DEFAULT_PATTERN, text)
    if not m:
        return None
    return m.group(1) if m.groups() else m.group(0)


def send_webhook(db, req: CodeRequest, event: str):
    key = db.get(ApiKey, req.api_key_id) if req.api_key_id else None
    if not key or not key.webhook_url:
        return
    body = json.dumps({"event": event, "request_id": req.public_id, "status": req.status,
                       "external_reference": req.external_reference})
    ts = str(int(time.time()))
    try:
        httpx.post(key.webhook_url, content=body, timeout=10, headers={
            "Content-Type": "application/json", "X-CodeCenter-Timestamp": ts,
            "X-CodeCenter-Signature": sign_webhook(key.webhook_secret, body, ts)})
    except Exception as e:  # no bloquea el flujo
        log.warning("webhook falló: %s", e)


def process_request(public_id: str, fetch=gmail.list_messages):
    deadline = time.time() + settings.poll_max_seconds
    while time.time() < deadline:
        with SessionLocal() as db:
            req = db.query(CodeRequest).filter_by(public_id=public_id).one()
            if req.status in FINAL or req.status == "code_found":
                return
            svc, mb = db.get(Service, req.service_id), db.get(Mailbox, req.mailbox_id)
            req.status, req.attempts = "processing", req.attempts + 1
            try:
                since = int(req.requested_at.replace(tzinfo=timezone.utc).timestamp()) - 60
                for msg in fetch(decrypt(mb.enc_refresh_token), svc.senders, since):
                    if msg["ts"] < since:
                        continue
                    code = extract_code(svc, msg)
                    if not code:
                        continue
                    try:
                        with db.begin_nested():
                            db.add(UsedMessage(mailbox_id=mb.id, message_id=msg["id"]))
                    except IntegrityError:
                        continue  # mensaje ya entregado a otra solicitud
                    req.enc_code, req.status = encrypt(code), "code_found"
                    req.processed_at = now()
                    req.expires_at = now() + timedelta(seconds=svc.ttl_seconds)
                    mb.last_sync, mb.last_error = now(), ""
                    audit(db, "engine", "code_found", req.public_id)
                    db.commit()
                    send_webhook(db, req, "code_request.code_found")
                    return
                mb.last_sync, mb.last_error = now(), ""
            except Exception as e:
                mb.status, mb.last_error = "error", str(e)[:300]
                req.error = str(e)[:300]
            db.commit()
        time.sleep(settings.poll_seconds)
    with SessionLocal() as db:
        req = db.query(CodeRequest).filter_by(public_id=public_id).one()
        if req.status not in FINAL and req.status != "code_found":
            req.status = "failed" if req.error else "expired"
            req.processed_at = now()
            audit(db, "engine", req.status, req.public_id)
            db.commit()
            send_webhook(db, req, f"code_request.{req.status}")
