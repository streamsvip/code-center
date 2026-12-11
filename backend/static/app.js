const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = d => d ? new Date(d + "Z").toLocaleString() : "—";
let token = localStorage.cc_token, role = localStorage.cc_role, services = [];
const ST = { pending: ["Pendiente", "wa"], processing: ["Procesando", "wa"], code_found: ["Código encontrado", "ok"], delivered: ["Entregado", "ok"], expired: ["Expirado", "er"], failed: ["Fallido", "er"], cancelled: ["Cancelado", ""] };
const tag = s => { const [t, c] = ST[s] || [s, ""]; return `<span class="tag ${c}">${t}</span>` };

async function api(path, o = {}) {
  const r = await fetch("/api/v1" + path, { method: o.method || "GET", headers: { "Content-Type": "application/json", ...(token ? { Authorization: "Bearer " + token } : {}) }, body: o.body ? JSON.stringify(o.body) : undefined });
  const d = await r.json().catch(() => ({}));
  if (r.status === 401 && token) { logout(); throw new Error("Tu sesión expiró. Vuelve a entrar."); }
  if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Revisa los datos ingresados");
  return d;
}
const notify = (html, type = "ok") => { const m = $("#msg"); if (m) m.innerHTML = `<div class="msg ${type}">${esc(html)}</div>`; };
const guard = fn => async (...a) => { try { await fn(...a) } catch (e) { notify(e.message, "er") } };
const table = (cols, rows, empty) => rows.length ? `<div class="tw"><table><tr>${cols.map(c => `<th>${c[0]}</th>`).join("")}</tr>${rows.map(r => `<tr>${cols.map(c => `<td>${c[1](r)}</td>`).join("")}</tr>`).join("")}</table></div>` : `<div class="empty">${empty}</div>`;

function logout() { localStorage.clear(); token = role = null; render(); }
const IC = { inicio: "M3 12 12 4l9 8M5 10v10h14V10", proveedores: "M16 11a4 4 0 1 0-8 0M4 21a8 8 0 0 1 16 0", servicios: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z", asignaciones: "M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1", solicitudes: "M4 13h4l2 3h4l2-3h4M4 13V6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v7M4 13v5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5", enlaces: "M12 3v18M3 12h18", api: "M15 7a4 4 0 1 1-3 6.5L4 21v-3H1v-3h3l5.5-5.5A4 4 0 0 1 15 7z", auditoria: "M12 3l8 3v6c0 5-3.5 8-8 9-4.500-1-8-4-8-9V6z", correos: "M3 6h18v12H3zM3 7l9 7 9-7" };
const ico = k => `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${IC[k] || IC.inicio}"/></svg>`;
const MENU = {
  admin: [["inicio", "Resumen"], ["proveedores", "Proveedores"], ["servicios", "Servicios"], ["asignaciones", "Clientes"], ["solicitudes", "Solicitudes"], ["enlaces", "Enlaces"], ["api", "API y webhooks"], ["auditoria", "Auditoría"]],
  provider: [["inicio", "Resumen"], ["correos", "Mis correos"], ["solicitudes", "Solicitudes"]],
};

async function render() {
  const app = $("#app");
  if (!token) {
    const chk = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12l5 5 9-10"/></svg>';
    app.innerHTML = `<div class="login split"><aside class="hero"><div class="brand"><img src="/favicon.svg" alt="">CODE <b>CENTER</b></div><h2>Códigos de verificación, entregados al instante.</h2><p>Un solo motor para tus proveedores, tus clientes y tu panel de ventas.</p><ul><li>${chk}Conexión segura con Google, sin pedir contraseñas</li><li>API REST lista para integrar tu panel</li><li>Enlaces temporales con límite de uso</li></ul></aside><form class="box" id="lf"><h1>Iniciar sesión</h1><p class="sub">Accede a tu panel de CODE CENTER.</p><div id="msg"></div>
    <label for="e">Correo</label><input id="e" type="email" required autocomplete="username"><label for="p">Contraseña</label><input id="p" type="password" required autocomplete="current-password">
    <button style="width:100%;margin-top:22px">Entrar</button></form></div>`;
    $("#lf").onsubmit = guard(async ev => { ev.preventDefault(); const d = await api("/auth/login", { method: "POST", body: { email: $("#e").value, password: $("#p").value } }); token = d.token; role = d.role; localStorage.cc_token = token; localStorage.cc_role = role; localStorage.cc_name = d.name; location.hash = "#/inicio"; render(); });
    return;
  }
  const view = (location.hash.split("?")[0].replace("#/", "")) || "inicio";
  app.innerHTML = `<div class="app"><nav class="side"><div class="brand"><img src="/favicon.svg" alt="">CODE <b>CENTER</b></div>${MENU[role].map(([k, t]) => `<a href="#/${k}" class="${k === view ? "on" : ""}">${ico(k)}${t}</a>`).join("")}<div class="who"><b>${esc(localStorage.cc_name || "")}</b>${role === "admin" ? "Administrador" : "Proveedor"}</div><a href="#" id="lo">${ico("auditoria")}Cerrar sesión</a></nav><main id="main"></main></div>`;
  $("#lo").onclick = e => { e.preventDefault(); logout() };
  if (!services.length) services = await api("/services").catch(() => []);
  try { await (VIEWS[view] || VIEWS.inicio)($("#main")); } catch (e) { $("#main").innerHTML = `<div class="msg er">${esc(e.message)}</div>`; }
}

const VIEWS = {
  async inicio(m) {
    const s = await api("/statistics"), max = Math.max(1, ...s.by_service.map(x => x.count));
    m.innerHTML = `<h1>Resumen</h1><p class="sub">Actividad de códigos en tiempo real.</p><div class="grid">
    ${[["Solicitudes", s.requests], ["Entregados", s.delivered], ["Fallidos o expirados", s.failed], ["Éxito", s.success_rate + "%"], ["Correos conectados", s.mailboxes], ...(role === "admin" ? [["Proveedores activos", `${s.active_providers}/${s.providers}`]] : [])].map(([l, n]) => `<div class="card stat"><div class="n">${n}</div><div class="l">${l}</div></div>`).join("")}</div>
    <div class="card"><h2>Servicios más solicitados</h2>${s.by_service.length ? s.by_service.map(x => `<div style="margin:10px 0"><div style="display:flex;justify-content:space-between"><span>${esc(x.service)}</span><b>${x.count}</b></div><div class="bar"><i style="width:${x.count * 100 / max}%"></i></div></div>`).join("") : '<div class="empty">Todavía no hay solicitudes.</div>'}</div>`;
  },
  async proveedores(m) {
    const list = await api("/providers");
    m.innerHTML = `<h1>Proveedores</h1><p class="sub">Cada proveedor administra solo sus correos y servicios.</p><div id="msg"></div>
    <div class="card"><h2>Nuevo proveedor</h2><form class="row" id="f"><div><label>Nombre</label><input id="n" required></div><div><label>Correo de acceso</label><input id="e" type="email" required></div><div><label>Contraseña (mín. 8)</label><input id="p" type="text" minlength="8" required></div><button>Crear</button></form></div>
    <div class="card">${table([["ID", r => r.id], ["Nombre", r => esc(r.name)], ["Correo", r => esc(r.email)], ["Correos", r => r.mailboxes], ["Solicitudes", r => r.requests], ["Entregas", r => r.delivered], ["Estado", r => `<span class="tag ${r.active ? "ok" : "er"}">${r.active ? "Activo" : "Suspendido"}</span>`], ["", r => `<button class="ghost sm" data-id="${r.id}" data-a="${r.active}">${r.active ? "Suspender" : "Activar"}</button>`]], list, "Aún no hay proveedores.")}</div>`;
    $("#f").onsubmit = guard(async e => { e.preventDefault(); await api("/providers", { method: "POST", body: { name: $("#n").value, email: $("#e").value, password: $("#p").value } }); render(); });
    m.querySelectorAll("button[data-id]").forEach(b => b.onclick = guard(async () => { await api("/providers/" + b.dataset.id, { method: "PATCH", body: { active: b.dataset.a !== "true" } }); render(); }));
  },
  async servicios(m) {
    services = await api("/services");
    m.innerHTML = `<h1>Servicios</h1><p class="sub">Define cómo reconocer el correo de cada plataforma y extraer su código.</p><div id="msg"></div>
    <div class="card"><h2>Agregar o editar servicio</h2><form id="f"><div class="row"><div><label>Identificador (ej. netflix)</label><input id="s" required pattern="[a-z0-9_-]+"></div><div><label>Nombre</label><input id="n" required></div><div><label>Vigencia del código (seg.)</label><input id="t" type="number" value="600" min="60"></div></div>
    <div class="row"><div><label>Remitentes (separados por coma)</label><input id="se" placeholder="netflix.com"></div><div><label>Palabras clave</label><input id="k" placeholder="código, code"></div><div><label>Patrón regex (opcional)</label><input id="pa" placeholder="(\\d{6})"></div></div><br><button>Guardar servicio</button></form></div>
    <div class="card">${table([["Servicio", r => `<b>${esc(r.name)}</b><br><small>${esc(r.slug)}</small>`], ["Remitentes", r => esc(r.senders.join(", "))], ["Palabras clave", r => esc(r.keywords.join(", "))], ["Patrón", r => esc(r.pattern || "automático")], ["Vigencia", r => r.ttl_seconds + " s"]], services, "Sin servicios.")}</div>`;
    const list = v => v.split(",").map(x => x.trim()).filter(Boolean);
    $("#f").onsubmit = guard(async e => { e.preventDefault(); await api("/services", { method: "POST", body: { slug: $("#s").value, name: $("#n").value, senders: list($("#se").value), keywords: list($("#k").value), pattern: $("#pa").value, ttl_seconds: +$("#t").value } }); render(); });
  },
  async asignaciones(m) {
    const [prov, asg] = await Promise.all([api("/providers"), api("/assignments")]);
    const pn = id => (prov.find(p => p.id === id) || {}).name || id, sn = id => (services.find(s => s.id === id) || {}).name || id;
    m.innerHTML = `<h1>Clientes y asignaciones</h1><p class="sub">Autoriza qué cliente puede pedir códigos de qué servicio y proveedor. Tu panel externo también puede hacerlo por API.</p><div id="msg"></div>
    <div class="card"><form class="row" id="f"><div><label>ID del cliente</label><input id="c" required></div><div><label>Proveedor</label><select id="p">${prov.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join("")}</select></div><div><label>Servicio</label><select id="s">${services.map(s => `<option value="${s.slug}">${esc(s.name)}</option>`).join("")}</select></div><div><label>Límite diario</label><input id="l" type="number" value="20" min="1"></div><button>Asignar</button></form></div>
    <div class="card">${table([["Cliente", r => esc(r.client)], ["Proveedor", r => esc(pn(r.provider_id))], ["Servicio", r => esc(sn(r.service_id))], ["Límite diario", r => r.daily_limit]], asg, "Sin asignaciones.")}</div>`;
    $("#f").onsubmit = guard(async e => { e.preventDefault(); await api(`/clients/${encodeURIComponent($("#c").value)}/assignments`, { method: "POST", body: { provider_id: +$("#p").value, service_id: $("#s").value, daily_limit: +$("#l").value } }); render(); });
  },
  async solicitudes(m) {
    const list = await api("/code-requests");
    m.innerHTML = `<h1>Solicitudes</h1><p class="sub">Últimas 200 solicitudes de códigos.</p><div class="card">${table([["ID", r => r.request_id], ["Fecha", r => fmt(r.requested_at)], ["Cliente", r => esc(r.client)], ["Servicio", r => esc((services.find(s => s.id === r.service_id) || {}).name)], ["Estado", r => tag(r.status)], ["Detalle", r => esc(r.error || "")]], list, "Aún no hay solicitudes.")}</div>`;
  },
  async correos(m) {
    const [mb, ps] = await Promise.all([api("/mailboxes"), api("/provider-services")]);
    const q = new URLSearchParams(location.hash.split("?")[1] || "");
    m.innerHTML = `<h1>Mis correos</h1><p class="sub">Conecta tu Gmail con un clic. Nunca pedimos tu contraseña.</p><div id="msg">${q.get("connected") ? '<div class="msg ok">Gmail conectado correctamente.</div>' : q.get("error") ? `<div class="msg er">No se pudo conectar (${esc(q.get("error"))}). Intenta de nuevo.</div>` : ""}</div>
    <div class="card"><button class="gbtn" id="g"><svg width="18" height="18" viewBox="0 0 48 48"><path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.9 6.1C12.4 13.6 17.7 9.5 24 9.5z"/><path fill="#4285F4" d="M46.5 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.7c-.6 3-2.3 5.5-4.8 7.2l7.6 5.9c4.4-4.1 7-10.1 7-17.6z"/><path fill="#FBBC05" d="M10.5 28.7c-.5-1.5-.8-3-.8-4.7s.3-3.2.8-4.7l-7.9-6.1C.9 16.5 0 20.1 0 24s.9 7.5 2.6 10.8l7.9-6.1z"/><path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.6-5.9c-2.1 1.4-4.9 2.3-8.3 2.3-6.3 0-11.6-4.1-13.5-9.8l-7.9 6.1C6.5 42.6 14.6 48 24 48z"/></svg>Conectar con Google</button></div>
    <div class="card"><h2>Correos conectados</h2>${table([["Correo", r => esc(r.email)], ["Estado", r => `<span class="tag ${r.status === "connected" ? "ok" : "er"}">${r.status === "connected" ? "Conectado" : "Con error"}</span>`], ["Última sincronización", r => fmt(r.last_sync)], ["Error", r => esc(r.last_error)], ["", r => `<button class="danger sm" data-d="${r.id}">Desconectar</button>`]], mb, "Aún no conectaste ningún correo.")}</div>
    <div class="card"><h2>Servicios que administras</h2>${mb.length ? table([["Servicio", s => esc(s.name)], ["Correo", s => { const cur = ps.find(p => p.service_id === s.id); return `<select data-s="${s.id}"><option value="">No usar</option>${mb.map(b => `<option value="${b.id}" ${cur && cur.mailbox_id === b.id && cur.active ? "selected" : ""}>${esc(b.email)}</option>`).join("")}</select>` }]], services, "") : '<div class="empty">Conecta un correo para asociarlo a servicios.</div>'}</div>`;
    $("#g").onclick = guard(async () => { const d = await api("/oauth/google/start"); location.href = d.url; });
    m.querySelectorAll("button[data-d]").forEach(b => b.onclick = guard(async () => { if (confirm("¿Desconectar este correo?")) { await api("/mailboxes/" + b.dataset.d, { method: "DELETE" }); render(); } }));
    m.querySelectorAll("select[data-s]").forEach(s => s.onchange = guard(async () => { const cur = ps.find(p => p.service_id == s.dataset.s); const mid = +s.value || (cur ? cur.mailbox_id : mb[0].id); await api("/provider-services", { method: "POST", body: { service_id: +s.dataset.s, mailbox_id: mid, active: !!s.value } }); notify("Guardado"); }));
  },
  async enlaces(m) {
    const [links, prov] = await Promise.all([api("/access-links"), api("/providers")]);
    m.innerHTML = `<h1>Enlaces temporales</h1><p class="sub">Entrega a un cliente un portal privado para pedir sus códigos.</p><div id="msg"></div>
    <div class="card"><form class="row" id="f"><div><label>ID del cliente</label><input id="c" required></div><div><label>Proveedor</label><select id="p">${prov.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join("")}</select></div><div><label>Servicios (coma)</label><input id="s" placeholder="netflix, disney" required></div><div><label>Máx. solicitudes</label><input id="x" type="number" value="10" min="1"></div><div><label>Horas de vigencia</label><input id="h" type="number" value="24" min="1"></div><button>Generar enlace</button></form></div>
    <div class="card">${table([["Cliente", r => esc(r.client)], ["Usos", r => `${r.uses}/${r.max}`], ["Expira", r => fmt(r.expires_at)], ["Estado", r => `<span class="tag ${r.active ? "ok" : "er"}">${r.active ? "Activo" : "Inactivo"}</span>`], ["", r => r.active ? `<button class="danger sm" data-r="${r.id}">Revocar</button>` : ""]], links, "Aún no generaste enlaces.")}</div>`;
    $("#f").onsubmit = guard(async e => { e.preventDefault(); const d = await api("/access-links", { method: "POST", body: { external_client_id: $("#c").value, provider_id: +$("#p").value, service_ids: $("#s").value.split(",").map(x => x.trim()).filter(Boolean), max_requests: +$("#x").value, hours: +$("#h").value } }); await navigator.clipboard?.writeText(d.url).catch(() => 0); notify("Enlace copiado: " + d.url); });
    m.querySelectorAll("button[data-r]").forEach(b => b.onclick = guard(async () => { await api("/access-links/" + b.dataset.r, { method: "DELETE" }); render(); }));
  },
  async api(m) {
    const keys = await api("/api-keys"), base = location.origin;
    m.innerHTML = `<h1>API y webhooks</h1><p class="sub">Conecta STREAMSVIP u otro panel. Cada integración tiene su propia clave.</p><div id="msg"></div>
    <div class="card"><h2>Nueva API Key</h2><form class="row" id="f"><div><label>Nombre de la integración</label><input id="n" required placeholder="STREAMSVIP"></div><div><label>URL de webhook (opcional)</label><input id="w" type="url" placeholder="https://tupanel.com/webhooks/codecenter"></div><button>Crear clave</button></form></div>
    <div class="card">${table([["Nombre", r => esc(r.name)], ["Prefijo", r => r.prefix + "…"], ["Webhook", r => esc(r.webhook_url || "—")], ["Estado", r => `<span class="tag ${r.active ? "ok" : "er"}">${r.active ? "Activa" : "Revocada"}</span>`], ["", r => r.active ? `<button class="danger sm" data-r="${r.id}">Revocar</button>` : ""]], keys, "Sin API Keys.")}</div>
    <div class="card"><h2>Ejemplo de uso</h2><pre>curl -X POST ${base}/api/v1/code-requests \\
  -H "X-API-Key: cc_live_..." -H "Idempotency-Key: order_12345" \\
  -H "Content-Type: application/json" \\
  -d '{"external_client_id":"client_123","provider_id":1,"service_id":"netflix","external_reference":"order_12345"}'

curl ${base}/api/v1/code-requests/req_xxxx -H "X-API-Key: cc_live_..."</pre><p>Documentación interactiva: <a href="/docs" target="_blank">/docs</a></p></div>`;
    $("#f").onsubmit = guard(async e => { e.preventDefault(); const d = await api("/api-keys", { method: "POST", body: { name: $("#n").value, webhook_url: $("#w").value } }); $("#msg").innerHTML = `<div class="msg ok"><b>Guarda estos datos ahora, no se mostrarán de nuevo.</b><br>API Key: <code>${esc(d.api_key)}</code><br>Secreto de webhook: <code>${esc(d.webhook_secret)}</code></div>`; });
    m.querySelectorAll("button[data-r]").forEach(b => b.onclick = guard(async () => { if (confirm("¿Revocar esta clave? Las integraciones que la usen dejarán de funcionar.")) { await api("/api-keys/" + b.dataset.r, { method: "DELETE" }); render(); } }));
  },
  async auditoria(m) {
    const l = await api("/audit-logs");
    m.innerHTML = `<h1>Auditoría</h1><p class="sub">Últimas 100 acciones del sistema.</p><div class="card">${table([["Fecha", r => fmt(r.at)], ["Actor", r => esc(r.actor)], ["Acción", r => esc(r.action)], ["Detalle", r => esc(r.detail)]], l, "Sin registros.")}</div>`;
  },
};
window.addEventListener("hashchange", render);
render();
