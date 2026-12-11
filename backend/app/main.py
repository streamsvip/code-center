import secrets, time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import engine as eng, gmail
from .config import settings
from .db import (ApiKey, AccessLink, Assignment, Audit, Base, CodeRequest, Mailbox, ProviderService,
                 Service, SessionLocal, User, audit, engine, now)
from .security import (decrypt, encrypt, hash_password, make_jwt, new_token, read_jwt, sha256,
                       verify_password)

SEED = [
    ("netflix", "Netflix", ["netflix.com"], ["código", "code", "codigo"]),
    ("disney", "Disney+", ["disneyplus.com", "disney"], ["código", "code", "passcode"]),
    ("paramount", "Paramount+", ["paramountplus.com", "paramount"], ["código", "code"]),
    ("prime", "Prime Video", ["amazon"], ["código", "code", "OTP"]),
    ("hbomax", "HBO Max", ["max.com", "hbomax.com"], ["código", "code"]),
    ("spotify", "Spotify", ["spotify.com"], ["código", "code"]),
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if not db.query(User).filter_by(role="admin").first():
            db.add(User(email=settings.admin_email, name="Administrador", role="admin",
                        password_hash=hash_password(settings.admin_password)))
        if not db.query(Service).count():
            for slug, name, senders, kw in SEED:
                db.add(Service(slug=slug, name=name, senders=senders, keywords=kw))
        db.commit()
    yield


app = FastAPI(title="CODE CENTER API", version="1.0.0", lifespan=lifespan)
v1 = "/api/v1"


def get_db():
    with SessionLocal() as db:
        yield db


def current_user(authorization: str = Header(default=""), db: Session = Depends(get_db)) -> User:
    try:
        data = read_jwt(authorization.removeprefix("Bearer ").strip())
        user = db.get(User, data["uid"])
    except Exception:
        raise HTTPException(401, "Sesión inválida o expirada")
    if not user or not user.active:
        raise HTTPException(401, "Cuenta desactivada")
    return user


def admin_only(u: User = Depends(current_user)) -> User:
    if u.role != "admin":
        raise HTTPException(403, "Solo el administrador puede hacer esto")
    return u


def provider_only(u: User = Depends(current_user)) -> User:
    if u.role != "provider":
        raise HTTPException(403, "Solo proveedores")
    return u


_hits: dict = defaultdict(deque)


def api_key_auth(x_api_key: str = Header(default=""), db: Session = Depends(get_db)) -> ApiKey:
    key = db.query(ApiKey).filter_by(key_hash=sha256(x_api_key), active=True).first() if x_api_key else None
    if not key:
        raise HTTPException(401, "API Key inválida o revocada")
    q, t = _hits[key.id], time.time()
    while q and q[0] < t - 60:
        q.popleft()
    if len(q) >= settings.rate_limit_per_minute:
        raise HTTPException(429, "Límite de peticiones por minuto superado")
    q.append(t)
    return key


def req_out(r: CodeRequest, show_code: bool = False) -> dict:
    out = {"request_id": r.public_id, "status": r.status, "client": r.external_client_id,
           "service_id": r.service_id, "provider_id": r.user_id, "external_reference": r.external_reference,
           "requested_at": r.requested_at, "processed_at": r.processed_at, "delivered_at": r.delivered_at,
           "expires_at": r.expires_at, "error": r.error or None}
    if show_code and r.status in ("code_found", "delivered") and r.expires_at and r.expires_at > now():
        out["code"] = decrypt(r.enc_code)
    return out


def deliver(db: Session, r: CodeRequest, show: bool = True) -> dict:
    """Marca como entregado la primera vez que el cliente autorizado consulta el código."""
    if r.status == "code_found" and r.expires_at and r.expires_at > now():
        r.status, r.delivered_at = "delivered", now()
        audit(db, f"client:{r.external_client_id}", "code_delivered", r.public_id)
        db.commit()
        eng.send_webhook(db, r, "code_request.delivered")
    elif r.status in ("code_found", "delivered") and r.expires_at and r.expires_at <= now():
        r.status = "expired"
        db.commit()
    return req_out(r, show)


def create_request(db: Session, bg: BackgroundTasks, client: str, provider_id: int, service_id: str,
                   ref: str, idem: str | None, key_id: int | None) -> CodeRequest:
    svc = db.query(Service).filter((Service.slug == service_id) | (Service.id == (int(service_id) if service_id.isdigit() else -1))).first()
    if not svc or not svc.active:
        raise HTTPException(404, "Servicio no disponible")
    if idem and key_id:
        dup = db.query(CodeRequest).filter_by(api_key_id=key_id, idempotency_key=idem).first()
        if dup:
            return dup
    asg = db.query(Assignment).filter_by(external_client_id=client, user_id=provider_id, service_id=svc.id).first()
    if not asg:
        raise HTTPException(403, "El cliente no tiene este servicio asignado con ese proveedor")
    ps = db.query(ProviderService).filter_by(user_id=provider_id, service_id=svc.id, active=True).first()
    prov = db.get(User, provider_id)
    if not ps or not prov or not prov.active:
        raise HTTPException(409, "El proveedor no tiene este servicio activo")
    day = now() - timedelta(days=1)
    used = db.query(CodeRequest).filter(CodeRequest.external_client_id == client, CodeRequest.service_id == svc.id,
                                        CodeRequest.requested_at > day).count()
    if used >= asg.daily_limit:
        raise HTTPException(429, "Límite diario de solicitudes alcanzado")
    busy = db.query(CodeRequest).filter(CodeRequest.external_client_id == client, CodeRequest.service_id == svc.id,
                                        CodeRequest.status.in_(["pending", "processing"])).first()
    if busy:
        return busy  # evita solicitudes duplicadas simultáneas
    r = CodeRequest(public_id="req_" + secrets.token_hex(6), external_client_id=client, user_id=provider_id,
                    service_id=svc.id, mailbox_id=ps.mailbox_id, api_key_id=key_id, external_reference=ref,
                    idempotency_key=idem)
    db.add(r)
    audit(db, f"client:{client}", "code_request.created", r.public_id)
    db.commit()
    bg.add_task(eng.process_request, r.public_id)
    return r


# ---------- Auth ----------
class Login(BaseModel):
    email: str
    password: str


@app.post(v1 + "/auth/login", tags=["Auth"])
def login(b: Login, db: Session = Depends(get_db)):
    u = db.query(User).filter_by(email=b.email.strip().lower()).first()
    if not u or not u.active or not verify_password(b.password, u.password_hash):
        raise HTTPException(401, "Correo o contraseña incorrectos")
    return {"token": make_jwt({"uid": u.id}, 60 * 12), "role": u.role, "name": u.name or u.email}


@app.get(v1 + "/me", tags=["Auth"])
def me(u: User = Depends(current_user)):
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role}


# ---------- Proveedores (admin) ----------
class ProviderIn(BaseModel):
    email: str
    name: str = ""
    password: str = Field(min_length=8)


@app.post(v1 + "/providers", tags=["Proveedores"])
def create_provider(b: ProviderIn, a: User = Depends(admin_only), db: Session = Depends(get_db)):
    email = b.email.strip().lower()
    if db.query(User).filter_by(email=email).first():
        raise HTTPException(409, "Ya existe un usuario con ese correo")
    u = User(email=email, name=b.name, role="provider", password_hash=hash_password(b.password))
    db.add(u)
    audit(db, a.email, "provider.created", email)
    db.commit()
    return {"id": u.id, "email": u.email, "name": u.name}


@app.get(v1 + "/providers", tags=["Proveedores"])
def list_providers(a: User = Depends(admin_only), db: Session = Depends(get_db)):
    out = []
    for u in db.query(User).filter_by(role="provider").all():
        total = db.query(CodeRequest).filter_by(user_id=u.id).count()
        ok = db.query(CodeRequest).filter(CodeRequest.user_id == u.id, CodeRequest.status.in_(["delivered", "code_found"])).count()
        out.append({"id": u.id, "name": u.name, "email": u.email, "active": u.active,
                    "mailboxes": db.query(Mailbox).filter_by(user_id=u.id).count(), "requests": total, "delivered": ok})
    return out


class ProviderPatch(BaseModel):
    active: bool


@app.patch(v1 + "/providers/{pid}", tags=["Proveedores"])
def patch_provider(pid: int, b: ProviderPatch, a: User = Depends(admin_only), db: Session = Depends(get_db)):
    u = db.get(User, pid)
    if not u or u.role != "provider":
        raise HTTPException(404, "Proveedor no encontrado")
    u.active = b.active
    audit(db, a.email, "provider.status", f"{u.email}={b.active}")
    db.commit()
    return {"id": u.id, "active": u.active}


# ---------- Servicios ----------
class ServiceIn(BaseModel):
    slug: str
    name: str
    senders: list[str] = []
    keywords: list[str] = []
    pattern: str = ""
    ttl_seconds: int = 600


def svc_out(s: Service):
    return {"id": s.id, "slug": s.slug, "name": s.name, "active": s.active, "senders": s.senders,
            "keywords": s.keywords, "pattern": s.pattern, "ttl_seconds": s.ttl_seconds}


@app.get(v1 + "/services", tags=["Servicios"])
def list_services(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return [svc_out(s) for s in db.query(Service).order_by(Service.name)]


@app.post(v1 + "/services", tags=["Servicios"])
def upsert_service(b: ServiceIn, a: User = Depends(admin_only), db: Session = Depends(get_db)):
    import re
    if b.pattern:
        try:
            re.compile(b.pattern)
        except re.error:
            raise HTTPException(422, "El patrón de extracción no es una expresión regular válida")
    s = db.query(Service).filter_by(slug=b.slug.strip().lower()).first() or Service(slug=b.slug.strip().lower())
    s.name, s.senders, s.keywords, s.pattern, s.ttl_seconds = b.name, b.senders, b.keywords, b.pattern, b.ttl_seconds
    db.add(s)
    audit(db, a.email, "service.saved", s.slug)
    db.commit()
    return svc_out(s)


# ---------- Correos (proveedor): conectar Gmail con un clic ----------
@app.get(v1 + "/oauth/google/start", tags=["Correos"])
def google_start(u: User = Depends(provider_only)):
    if not settings.google_client_id:
        raise HTTPException(503, "Falta configurar GOOGLE_CLIENT_ID y GOOGLE_CLIENT_SECRET en el servidor")
    return {"url": gmail.auth_url(make_jwt({"uid": u.id, "p": "gmail"}, 10))}


@app.get(v1 + "/oauth/google/callback", tags=["Correos"], include_in_schema=False)
def google_callback(code: str = "", state: str = "", error: str = "", db: Session = Depends(get_db)):
    if error or not code:
        return RedirectResponse("/#/correos?error=" + (error or "cancelado"))
    try:
        uid = read_jwt(state)["uid"]
        tok = gmail.exchange_code(code)
    except Exception:
        return RedirectResponse("/#/correos?error=autorizacion_fallida")
    if not tok.get("refresh_token"):
        return RedirectResponse("/#/correos?error=sin_refresh_token")
    mb = db.query(Mailbox).filter_by(user_id=uid, email=tok["email"]).first() or Mailbox(user_id=uid, email=tok["email"], enc_refresh_token="")
    mb.enc_refresh_token, mb.status, mb.last_error = encrypt(tok["refresh_token"]), "connected", ""
    db.add(mb)
    audit(db, f"user:{uid}", "mailbox.connected", tok["email"])
    db.commit()
    return RedirectResponse("/#/correos?connected=1")


@app.get(v1 + "/mailboxes", tags=["Correos"])
def list_mailboxes(u: User = Depends(current_user), db: Session = Depends(get_db)):
    q = db.query(Mailbox)
    if u.role == "provider":
        q = q.filter_by(user_id=u.id)
    return [{"id": m.id, "email": m.email, "provider_id": m.user_id, "status": m.status,
             "last_sync": m.last_sync, "last_error": m.last_error} for m in q]


@app.delete(v1 + "/mailboxes/{mid}", tags=["Correos"])
def delete_mailbox(mid: int, u: User = Depends(provider_only), db: Session = Depends(get_db)):
    m = db.query(Mailbox).filter_by(id=mid, user_id=u.id).first()
    if not m:
        raise HTTPException(404, "Correo no encontrado")
    db.query(ProviderService).filter_by(mailbox_id=m.id).delete()
    db.delete(m)
    audit(db, u.email, "mailbox.disconnected", m.email)
    db.commit()
    return {"ok": True}


class LinkSvc(BaseModel):
    service_id: int
    mailbox_id: int
    active: bool = True


@app.post(v1 + "/provider-services", tags=["Correos"])
def link_service(b: LinkSvc, u: User = Depends(provider_only), db: Session = Depends(get_db)):
    if not db.query(Mailbox).filter_by(id=b.mailbox_id, user_id=u.id).first():
        raise HTTPException(404, "Correo no encontrado")
    if not db.get(Service, b.service_id):
        raise HTTPException(404, "Servicio no encontrado")
    ps = db.query(ProviderService).filter_by(user_id=u.id, service_id=b.service_id).first() or ProviderService(user_id=u.id, service_id=b.service_id, mailbox_id=b.mailbox_id)
    ps.mailbox_id, ps.active = b.mailbox_id, b.active
    db.add(ps)
    db.commit()
    return {"ok": True}


@app.get(v1 + "/provider-services", tags=["Correos"])
def my_services(u: User = Depends(provider_only), db: Session = Depends(get_db)):
    return [{"service_id": p.service_id, "mailbox_id": p.mailbox_id, "active": p.active}
            for p in db.query(ProviderService).filter_by(user_id=u.id)]


# ---------- Clientes y asignaciones ----------
class AssignIn(BaseModel):
    provider_id: int
    service_id: str
    daily_limit: int = 20


@app.post(v1 + "/clients/{client_id}/assignments", tags=["Clientes"])
def assign(client_id: str, b: AssignIn, a: User = Depends(admin_only), db: Session = Depends(get_db)):
    return _assign(db, client_id, b)


def _assign(db: Session, client_id: str, b: AssignIn):
    svc = db.query(Service).filter_by(slug=b.service_id).first()
    if not svc or not db.get(User, b.provider_id):
        raise HTTPException(404, "Proveedor o servicio no encontrado")
    a = db.query(Assignment).filter_by(external_client_id=client_id, user_id=b.provider_id, service_id=svc.id).first() or Assignment(external_client_id=client_id, user_id=b.provider_id, service_id=svc.id)
    a.daily_limit = b.daily_limit
    db.add(a)
    db.commit()
    return {"client_id": client_id, "provider_id": b.provider_id, "service_id": svc.slug}


@app.post(v1 + "/integration/clients/{client_id}/assignments", tags=["Integración"])
def assign_ext(client_id: str, b: AssignIn, k: ApiKey = Depends(api_key_auth), db: Session = Depends(get_db)):
    return _assign(db, client_id, b)


@app.get(v1 + "/assignments", tags=["Clientes"])
def list_assignments(a: User = Depends(admin_only), db: Session = Depends(get_db)):
    return [{"id": x.id, "client": x.external_client_id, "provider_id": x.user_id, "service_id": x.service_id,
             "daily_limit": x.daily_limit} for x in db.query(Assignment)]


# ---------- Solicitudes: API para paneles externos ----------
class CodeReqIn(BaseModel):
    external_client_id: str
    provider_id: int
    service_id: str
    external_reference: str = ""


@app.post(v1 + "/code-requests", tags=["Integración"])
def api_create(b: CodeReqIn, bg: BackgroundTasks, idempotency_key: str | None = Header(default=None),
               k: ApiKey = Depends(api_key_auth), db: Session = Depends(get_db)):
    r = create_request(db, bg, b.external_client_id, b.provider_id, b.service_id, b.external_reference, idempotency_key, k.id)
    return {"success": True, "request_id": r.public_id, "status": r.status}


@app.get(v1 + "/code-requests/{rid}", tags=["Integración"])
def api_get(rid: str, k: ApiKey = Depends(api_key_auth), db: Session = Depends(get_db)):
    r = db.query(CodeRequest).filter_by(public_id=rid, api_key_id=k.id).first()
    if not r:
        raise HTTPException(404, "Solicitud no encontrada")
    return deliver(db, r)


@app.post(v1 + "/code-requests/{rid}/cancel", tags=["Integración"])
def api_cancel(rid: str, k: ApiKey = Depends(api_key_auth), db: Session = Depends(get_db)):
    r = db.query(CodeRequest).filter_by(public_id=rid, api_key_id=k.id).first()
    if not r:
        raise HTTPException(404, "Solicitud no encontrada")
    if r.status in ("pending", "processing"):
        r.status = "cancelled"
        db.commit()
    return req_out(r)


@app.get(v1 + "/clients/{client_id}/code-requests", tags=["Integración"])
def client_history(client_id: str, k: ApiKey = Depends(api_key_auth), db: Session = Depends(get_db)):
    q = db.query(CodeRequest).filter_by(external_client_id=client_id, api_key_id=k.id).order_by(CodeRequest.id.desc()).limit(50)
    return [req_out(r) for r in q]


@app.get(v1 + "/code-requests", tags=["Solicitudes"])
def list_requests(u: User = Depends(current_user), db: Session = Depends(get_db)):
    q = db.query(CodeRequest).order_by(CodeRequest.id.desc()).limit(200)
    if u.role == "provider":
        q = db.query(CodeRequest).filter_by(user_id=u.id).order_by(CodeRequest.id.desc()).limit(200)
    return [req_out(r) for r in q]


# ---------- API Keys ----------
class KeyIn(BaseModel):
    name: str
    webhook_url: str = ""


@app.post(v1 + "/api-keys", tags=["API Keys"])
def create_key(b: KeyIn, a: User = Depends(admin_only), db: Session = Depends(get_db)):
    raw, secret = new_token("cc_live_"), new_token("whsec_")
    k = ApiKey(name=b.name, prefix=raw[:14], key_hash=sha256(raw), webhook_url=b.webhook_url, webhook_secret=secret)
    db.add(k)
    audit(db, a.email, "api_key.created", b.name)
    db.commit()
    return {"id": k.id, "api_key": raw, "webhook_secret": secret, "aviso": "Guarda la clave ahora: no se volverá a mostrar."}


@app.get(v1 + "/api-keys", tags=["API Keys"])
def list_keys(a: User = Depends(admin_only), db: Session = Depends(get_db)):
    return [{"id": k.id, "name": k.name, "prefix": k.prefix, "active": k.active, "webhook_url": k.webhook_url} for k in db.query(ApiKey)]


@app.delete(v1 + "/api-keys/{kid}", tags=["API Keys"])
def revoke_key(kid: int, a: User = Depends(admin_only), db: Session = Depends(get_db)):
    k = db.get(ApiKey, kid)
    if not k:
        raise HTTPException(404, "API Key no encontrada")
    k.active = False
    audit(db, a.email, "api_key.revoked", k.name)
    db.commit()
    return {"ok": True}


# ---------- Enlaces temporales y portal del cliente ----------
class LinkIn(BaseModel):
    external_client_id: str
    provider_id: int
    service_ids: list[str]
    max_requests: int = 10
    hours: int = 24


@app.post(v1 + "/access-links", tags=["Enlaces"])
def create_link(b: LinkIn, a: User = Depends(admin_only), db: Session = Depends(get_db)):
    ids = []
    for slug in b.service_ids:
        s = db.query(Service).filter_by(slug=slug).first()
        if not s or not db.query(Assignment).filter_by(external_client_id=b.external_client_id, user_id=b.provider_id, service_id=s.id).first():
            raise HTTPException(422, f"El cliente no tiene asignado '{slug}' con ese proveedor")
        ids.append(s.id)
    raw = new_token("")
    db.add(AccessLink(token_hash=sha256(raw), external_client_id=b.external_client_id, user_id=b.provider_id,
                      service_ids=ids, max_requests=b.max_requests, expires_at=now() + timedelta(hours=b.hours)))
    audit(db, a.email, "access_link.created", b.external_client_id)
    db.commit()
    return {"url": f"{settings.base_url}/portal.html?t={raw}", "expires_in_hours": b.hours}


@app.get(v1 + "/access-links", tags=["Enlaces"])
def list_links(a: User = Depends(admin_only), db: Session = Depends(get_db)):
    return [{"id": l.id, "client": l.external_client_id, "uses": l.uses, "max": l.max_requests,
             "expires_at": l.expires_at, "active": l.active and l.expires_at > now()} for l in db.query(AccessLink).order_by(AccessLink.id.desc())]


@app.delete(v1 + "/access-links/{lid}", tags=["Enlaces"])
def revoke_link(lid: int, a: User = Depends(admin_only), db: Session = Depends(get_db)):
    l = db.get(AccessLink, lid)
    if not l:
        raise HTTPException(404, "Enlace no encontrado")
    l.active = False
    db.commit()
    return {"ok": True}


def valid_link(db: Session, t: str) -> AccessLink:
    l = db.query(AccessLink).filter_by(token_hash=sha256(t)).first()
    if not l or not l.active or l.expires_at <= now():
        raise HTTPException(410, "Este enlace expiró o fue revocado")
    return l


@app.get(v1 + "/portal/{t}", tags=["Portal"])
def portal_info(t: str, db: Session = Depends(get_db)):
    l = valid_link(db, t)
    svcs = [db.get(Service, i) for i in l.service_ids]
    hist = db.query(CodeRequest).filter_by(external_client_id=l.external_client_id, user_id=l.user_id).order_by(CodeRequest.id.desc()).limit(10)
    return {"client": l.external_client_id, "remaining": max(l.max_requests - l.uses, 0), "expires_at": l.expires_at,
            "services": [{"slug": s.slug, "name": s.name} for s in svcs if s], "history": [req_out(r) for r in hist]}


class PortalReq(BaseModel):
    service: str


@app.post(v1 + "/portal/{t}/request", tags=["Portal"])
def portal_request(t: str, b: PortalReq, bg: BackgroundTasks, db: Session = Depends(get_db)):
    l = valid_link(db, t)
    s = db.query(Service).filter_by(slug=b.service).first()
    if not s or s.id not in l.service_ids:
        raise HTTPException(403, "Servicio no permitido en este enlace")
    if l.uses >= l.max_requests:
        raise HTTPException(429, "Ya usaste todas las solicitudes de este enlace")
    r = create_request(db, bg, l.external_client_id, l.user_id, s.slug, "portal", None, None)
    l.uses += 1
    db.commit()
    return {"request_id": r.public_id, "status": r.status}


@app.get(v1 + "/portal/{t}/request/{rid}", tags=["Portal"])
def portal_status(t: str, rid: str, db: Session = Depends(get_db)):
    l = valid_link(db, t)
    r = db.query(CodeRequest).filter_by(public_id=rid, external_client_id=l.external_client_id, user_id=l.user_id).first()
    if not r:
        raise HTTPException(404, "Solicitud no encontrada")
    return deliver(db, r)


# ---------- Estadísticas y auditoría ----------
@app.get(v1 + "/statistics", tags=["Estadísticas"])
def stats(u: User = Depends(current_user), db: Session = Depends(get_db)):
    q = db.query(CodeRequest)
    if u.role == "provider":
        q = q.filter_by(user_id=u.id)
    total = q.count()
    ok = q.filter(CodeRequest.status.in_(["delivered", "code_found"])).count()
    failed = q.filter(CodeRequest.status.in_(["failed", "expired"])).count()
    by_service = (q.with_entities(CodeRequest.service_id, func.count()).group_by(CodeRequest.service_id).all())
    names = {s.id: s.name for s in db.query(Service)}
    res = {"requests": total, "delivered": ok, "failed": failed, "success_rate": round(ok * 100 / total, 1) if total else 0,
           "by_service": [{"service": names.get(i, str(i)), "count": c} for i, c in by_service],
           "mailboxes": db.query(Mailbox).filter(Mailbox.user_id == u.id).count() if u.role == "provider" else db.query(Mailbox).count()}
    if u.role == "admin":
        res["providers"] = db.query(User).filter_by(role="provider").count()
        res["active_providers"] = db.query(User).filter_by(role="provider", active=True).count()
    return res


@app.get(v1 + "/audit-logs", tags=["Estadísticas"])
def audit_logs(a: User = Depends(admin_only), db: Session = Depends(get_db)):
    return [{"at": x.created_at, "actor": x.actor, "action": x.action, "detail": x.detail}
            for x in db.query(Audit).order_by(Audit.id.desc()).limit(100)]


@app.get("/health", include_in_schema=False)
def health():
    return {"ok": True}


app.mount("/", StaticFiles(directory=Path(__file__).parent.parent / "static", html=True), name="static")
