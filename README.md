# CODE CENTER

Motor que lee códigos de verificación de buzones Gmail autorizados y los entrega por API, portal o webhook.

## Arrancar (local)
```
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload
```
Abre http://localhost:8000 (admin por defecto: `admin@codecenter.local` / `Admin12345!`, cámbialo en `.env`).
Swagger: http://localhost:8000/docs · Pruebas: `python -m pytest tests`

## Producción (VPS con Docker)
```
cp .env.example .env   # completa los valores
docker compose up -d --build
```
Pon un proxy HTTPS (Caddy o Nginx) delante del puerto 8000. `BASE_URL` debe ser tu dominio https.

## Conectar Gmail (un clic para el proveedor)
1. console.cloud.google.com → crea un proyecto → **APIs y servicios → Biblioteca → Gmail API → Habilitar**.
2. **Pantalla de consentimiento OAuth** → tipo *Externo* → agrega el alcance `.../auth/gmail.readonly`.
3. **Credenciales → Crear → ID de cliente OAuth → Aplicación web**. URI de redirección autorizado:
   `https://TU-DOMINIO/api/v1/oauth/google/callback` (en local: `http://localhost:8000/api/v1/oauth/google/callback`).
4. Copia ID y secreto a `GOOGLE_CLIENT_ID` y `GOOGLE_CLIENT_SECRET` en `.env` y reinicia.
5. Para que **cualquier** cuenta Gmail pueda conectarse, publica la app (*En producción*) y completa la verificación de Google
   (`gmail.readonly` es un alcance restringido). Mientras esté en *Pruebas* solo funcionan hasta 100 correos que agregues como usuarios de prueba.

## Integrar STREAMSVIP
1. Panel → **API y webhooks** → crea la clave (guárdala, se muestra una vez).
2. Registra proveedores y servicios; asigna clientes con `POST /api/v1/integration/clients/{id}/assignments`.
3. Pedir código: `POST /api/v1/code-requests` (con `Idempotency-Key`) y consultar `GET /api/v1/code-requests/{id}`.
4. Webhook: cabeceras `X-CodeCenter-Timestamp` y `X-CodeCenter-Signature` = `sha256=HMAC(secreto, timestamp + "." + cuerpo)`.

## Encender y apagar a mano (PC)
- Windows: doble clic en `iniciar.bat`. Linux/Mac: `./iniciar.sh`.
- Mientras la ventana esté abierta, CODE CENTER está activo; al cerrarla, se apaga.
- Para que sea accesible desde internet con HTTPS y dirección fija (necesario para Google OAuth y para tus clientes), usa un túnel de Cloudflare con un dominio propio:
  `cloudflared tunnel run codecenter` apuntando a `http://localhost:8000`. Pon esa dirección en `BASE_URL`.
