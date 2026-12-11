import os, time
os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["POLL_SECONDS"] = "0"
os.environ["POLL_MAX_SECONDS"] = "3"
from fastapi.testclient import TestClient
from app.main import app
from app import engine as eng
from app.db import Mailbox, SessionLocal
from app.security import encrypt


def test_full_flow():
    with TestClient(app) as c:
        tok = c.post("/api/v1/auth/login", json={"email": "admin@codecenter.local", "password": "Admin12345!"}).json()["token"]
        A = {"Authorization": f"Bearer {tok}"}
        assert c.post("/api/v1/auth/login", json={"email": "x@x.com", "password": "bad"}).status_code == 401
        p = c.post("/api/v1/providers", json={"email": "prov@x.com", "name": "Prov", "password": "Prov12345!"}, headers=A).json()
        ptok = c.post("/api/v1/auth/login", json={"email": "prov@x.com", "password": "Prov12345!"}).json()["token"]
        P = {"Authorization": f"Bearer {ptok}"}
        assert c.get("/api/v1/providers", headers=P).status_code == 403
        with SessionLocal() as db:
            mb = Mailbox(user_id=p["id"], email="m@gmail.com", enc_refresh_token=encrypt("rt"))
            db.add(mb); db.commit(); mid = mb.id
        svc = [s for s in c.get("/api/v1/services", headers=P).json() if s["slug"] == "netflix"][0]
        assert c.post("/api/v1/provider-services", json={"service_id": svc["id"], "mailbox_id": mid}, headers=P).status_code == 200
        key = c.post("/api/v1/api-keys", json={"name": "streamsvip"}, headers=A).json()
        K = {"X-API-Key": key["api_key"]}
        assert c.post("/api/v1/integration/clients/cli1/assignments", json={"provider_id": p["id"], "service_id": "netflix"}, headers=K).status_code == 200
        body = {"external_client_id": "cli1", "provider_id": p["id"], "service_id": "netflix", "external_reference": "o1"}
        assert c.post("/api/v1/code-requests", json={**body, "external_client_id": "otro"}, headers=K).status_code == 403
        r = c.post("/api/v1/code-requests", json=body, headers={**K, "Idempotency-Key": "abc"}).json()
        r2 = c.post("/api/v1/code-requests", json=body, headers={**K, "Idempotency-Key": "abc"}).json()
        assert r["request_id"] == r2["request_id"]
        # TestClient ya ejecutó la tarea de fondo con Gmail real (falla sin credenciales): relanzamos con correo simulado
        fake = lambda rt, senders, since: [{"id": "m1", "from": "Netflix <info@netflix.com>", "subject": "Tu código de acceso",
                                            "body": "Usa el código 482910 para iniciar sesión", "ts": int(time.time())}]
        from app.db import CodeRequest
        with SessionLocal() as db:
            q = db.query(CodeRequest).filter_by(public_id=r["request_id"]).one()
            q.status, q.error = "pending", ""; db.commit()
        eng.process_request(r["request_id"], fetch=fake)
        got = c.get(f"/api/v1/code-requests/{r['request_id']}", headers=K).json()
        assert got["status"] == "delivered" and got["code"] == "482910", got
        # aislamiento: el proveedor no ve datos ajenos y otro key no ve la solicitud
        key2 = c.post("/api/v1/api-keys", json={"name": "otro"}, headers=A).json()
        assert c.get(f"/api/v1/code-requests/{r['request_id']}", headers={"X-API-Key": key2["api_key"]}).status_code == 404
        assert c.get("/api/v1/code-requests", headers=P).json()[0]["request_id"] == r["request_id"]
        # enlace temporal
        l = c.post("/api/v1/access-links", json={"external_client_id": "cli1", "provider_id": p["id"], "service_ids": ["netflix"]}, headers=A).json()
        t = l["url"].split("t=")[1]
        assert c.get(f"/api/v1/portal/{t}").json()["services"][0]["slug"] == "netflix"
        assert c.get("/api/v1/portal/falso").status_code == 410
        assert c.get("/api/v1/statistics", headers=A).json()["delivered"] == 1
        c.delete(f"/api/v1/api-keys/{key['id']}", headers=A)
        assert c.get(f"/api/v1/code-requests/{r['request_id']}", headers=K).status_code == 401
