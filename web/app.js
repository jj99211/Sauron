"use strict";
// Panel de Sauron: lee /api/estado cada 3 s y pinta la vista.
const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
let E = null;            // último estado
let ipAnuncio = localStorage.getItem("sauron-ip") || "";

async function api(ruta, datos) {
  const op = datos === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(datos)};
  const r = await fetch(ruta, op);
  if (r.status === 401) { location.reload(); throw new Error("Sesión caducada"); }
  const j = await r.json();
  if (j.error) throw new Error(j.error);
  return j;
}

function mensaje(texto, tipo = "ok") {
  const d = document.createElement("div");
  d.className = "msg " + tipo;
  d.setAttribute("role", "status");
  d.textContent = texto;
  $("#mensajes").prepend(d);
  setTimeout(() => d.remove(), tipo === "error" ? 15000 : 6000);
}

async function accion(ruta, datos, espera) {
  if (espera) { $("#espera").textContent = espera; $("#espera").classList.remove("oculto"); }
  try {
    const r = await api(ruta, datos);
    await refrescar();
    return r;
  } catch (e) { mensaje(e.message, "error"); return null; }
  finally { $("#espera").classList.add("oculto"); }
}

// ---------------------------------------------------------------- vistas

function vista() {
  const v = (location.hash || "#examen").slice(1);
  document.querySelectorAll(".vista").forEach((s) => s.classList.toggle("oculto", s.id !== "v-" + v));
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("activa", a.dataset.vista === v));
  $("#menu-ayuda").classList.toggle("activa", v === "ayuda");
  cierraMenu();
  if (v === "perfiles") cargaPerfil($("#p-lista").value);
}
window.addEventListener("hashchange", vista);

function hace(seg) {
  if (seg == null) return "nunca";
  if (seg < 60) return `hace ${seg} s`;
  if (seg < 3600) return `hace ${Math.floor(seg / 60)} min`;
  return `hace ${Math.floor(seg / 3600)} h`;
}

const ESTADOS_SSH = {
  "ok": ["ok", "OK"], "sin-conexion": ["mal", "sin conexión"], "clave-cambiada": ["mal", "clave cambiada"],
  "sin-acceso": ["mal", "sin acceso"], "sin-sudo": ["mal", "sin sudo"], "lenta": ["med", "cortada"], "error": ["mal", "error"],
};

function pintaRed() {
  const R = E.red;
  if (!R || R.instalacion === "windows") { $("#p-red").classList.add("oculto"); return; }
  $("#p-red").classList.remove("oculto");
  $("#red-etiq").className = "etiq " + (R.activa ? "ok" : "");
  $("#red-etiq").textContent = R.activa ? "DHCP en marcha" : "apagada";
  $("#red-alarma").innerHTML = (R.alarma ? `<div class="msg error">${esc(R.alarma)}</div>` : "") +
    R.intrusos.map((o) => `<div class="msg aviso">Hay un servidor DHCP en la VM del ${esc(o.quien)} (ofrece ${esc(o.ip_ofrecida)}): tiene que quitarlo de la interfaz puente.</div>`).join("");
  const inst = {falta: "Para usar la red aislada, prepara este PC una vez: <code>sudo ./preparar_pc.sh</code> en la carpeta de Sauron.",
    desactualizado: "El ayudante de la red aislada es de otra versión de Sauron: vuelve a ejecutar <code>sudo ./preparar_pc.sh</code>."}[R.instalacion];
  $("#red-instalar").innerHTML = inst || "";
  $("#red-instalar").classList.toggle("oculto", !inst);
  $("#f-red").classList.toggle("oculto", R.activa || R.instalacion !== "ok");
  $("#red-activa").classList.toggle("oculto", !R.activa);
  if (!R.activa) {
    const sel = $("#red-if");
    if (document.activeElement !== sel) {
      const v = sel.value || R.config.interfaz;
      sel.innerHTML = R.interfaces.map((i) => `<option value="${esc(i.nombre)}">${esc(i.nombre)}${i.cable ? "" : " (sin cable)"}` +
        `${i.ips.length ? " · IP " + esc(i.ips.join(", ")) : ""}${i.salida ? " · tu salida a internet" : ""}</option>`).join("") ||
        `<option value="">no hay tarjetas de cable</option>`;
      if ([...sel.options].some((o) => o.value === v)) sel.value = v;
    }
    if (!$("#red-red").value) $("#red-red").value = R.config.red;
    return;
  }
  $("#red-datos").innerHTML = `DHCP en <b>${esc(R.interfaz)}</b>, red <b>${esc(R.red)}</b>. Este PC es <b>${esc(R.ip_pc)}</b> (puerta de enlace y DNS del aula). En marcha desde las ${esc((R.desde || "").slice(11))}.`;
  document.querySelectorAll("[data-internet]").forEach((b) => b.classList.toggle("sec", b.dataset.internet !== R.internet));
  const d = $("#red-dominios");
  if (document.activeElement !== d && !d.dataset.editado) d.value = R.dominios && R.dominios.length ? R.dominios.join(", ") : R.config.dominios;
  $("#t-concesiones tbody").innerHTML = R.concesiones.map((c) => `<tr><td class="mono">${esc(c.ip)}</td><td class="mono">${esc(c.mac)}</td>` +
    `<td>${esc(c.nombre)}</td><td>${c.alta ? esc(c.alta) : '<span class="suave">sin alta</span>'}</td></tr>`).join("") ||
    `<tr><td colspan="4" class="suave">Todavía ningún equipo ha pedido IP.</td></tr>`;
  $("#red-sondeo").textContent = R.ultimo_sondeo ? `Última comprobación: ${R.ultimo_sondeo.slice(11)}` : "";
}

function pinta() {
  $("#version").textContent = "v" + E.version;
  $("#pie-version").textContent = E.version;
  document.title = "Sauron " + E.version;
  document.querySelectorAll(".solo-linux").forEach((x) => x.classList.toggle("oculto", E.windows));
  document.querySelectorAll(".solo-windows").forEach((x) => x.classList.toggle("oculto", !E.windows));
  const ex = E.examen;
  $("#sin-examen").classList.toggle("oculto", !!ex);
  $("#con-examen").classList.toggle("oculto", !ex);
  pintaSelects();
  pintaExamenes();
  pintaAyuda();
  if (!ex) return;

  $("#e-titulo").textContent = ex.nombre + (ex.terminado ? " (terminado)" : "");
  $("#e-perfil").textContent = `Perfil: ${ex.perfil || "(ninguno)"} · creado ${ex.creado}`;
  $("#e-carpeta").textContent = ex.carpeta;
  const sw = (id, on, texto, boton) => {
    $(id).classList.toggle("on", !!on);
    $(id + "-t").textContent = texto;
    const b = $(id + " [data-opcion]");
    b.textContent = boton;
    b.className = "mini" + (on ? " sec" : "");
  };
  sw("#i-registro", ex.registro_abierto, ex.registro_abierto ? "Abierto: se aceptan altas" : "Cerrado: no se aceptan altas (los avisos siguen llegando)", ex.registro_abierto ? "Cerrar" : "Abrir");
  sw("#i-recogida", ex.recogida_activa, ex.recogida_activa ? `Activa, próxima en ${ex.proxima ?? 0} s` : "Parada", ex.recogida_activa ? "Parar" : "Activar");
  const b = E.buzon;
  sw("#i-buzon", ex.buzon_abierto && b.abierto, !b.disponible ? "No disponible con Sauron en Windows (solo en Linux)" : !b.preparado ? "No preparado en este PC (ver Ayuda)" :
    (b.abierto ? `Abierto: \\\\IP\\${b.recurso}` : "Cerrado") + ` · usuario ${b.usuario}, contraseña ${b.clave || "(no guardada)"}`, b.abierto ? "Cerrar" : "Abrir");
  if (document.activeElement !== $("#intervalo")) $("#intervalo").value = String(ex.intervalo);
  $("#terminar").classList.toggle("oculto", !!ex.terminado);
  $("#reanudar").classList.toggle("oculto", !ex.terminado);
  $("#p-alta").classList.toggle("oculto", !!ex.terminado);
  let aviso = "";
  if (E.error_registro) aviso = `<div class="msg error">${esc(E.error_registro)}</div>`;
  else if (!E.registro_escuchando && !ex.terminado) aviso = `<div class="msg aviso">El servicio de registro no está escuchando.</div>`;
  $("#aviso-registro").innerHTML = aviso;

  // Alta
  const ips = E.ips.map((x) => x.ip);
  if (E.red && E.red.activa && ips.includes(E.red.ip_pc) && ipAnuncio !== E.red.ip_pc) {
    ipAnuncio = E.red.ip_pc;  // con la red aislada, el alumnado solo llega a este PC por esa IP
    localStorage.setItem("sauron-ip", ipAnuncio);
  }
  if (!ips.includes(ipAnuncio)) ipAnuncio = ips[0] || "IP-DEL-PROFESOR";
  pintaRed();
  const sel = $("#ip-anuncio");
  if (document.activeElement !== sel) {
    sel.innerHTML = E.ips.map((x) => `<option value="${esc(x.ip)}">${esc(x.ip)} (${esc(x.interfaz)})</option>`).join("") || "<option>sin red</option>";
    sel.value = ipAnuncio;
  }
  const url = `http://${ipAnuncio}:${E.puerto_registro}`;
  $("#url-registro").textContent = url;
  $("#orden-alta").textContent = `wget -qO- ${url}/alta | sudo bash`;
  $("#orden-alta-win").textContent = `irm ${url}/alta.ps1 | iex`;
  $("#aviso-red").textContent = E.aviso_red;

  // Cifras
  const todas = ex.maquinas.filter((m) => m.tipo === "vm");
  const vms = todas.filter((m) => !m.finalizada);
  const cifra = (n, t) => `<div class="cifra"><b>${n}</b>${t}</div>`;
  $("#cifras").innerHTML = cifra(Object.keys(ex.puestos).length, "puestos con alumno") + cifra(todas.length, "VM dadas de alta") +
    cifra(vms.filter((m) => m.en_linea).length, "VM en línea") + cifra(vms.filter((m) => m.estado_ssh === "ok").length, "VM con recogida OK") +
    cifra(vms.filter((m) => m.estado_ssh && m.estado_ssh !== "ok").length, "VM con fallos") +
    cifra(todas.length - vms.length, "VM finalizadas") + cifra(ex.entregas.length, "ficheros entregados");

  pintaMaquinas(ex);
  $("#t-eventos tbody").innerHTML = ex.eventos.map((e) => `<tr><td class="mono">${esc(e.hora.slice(11))}</td><td>${esc(e.puesto)}</td>` +
    `<td><span class="etiq ${["error", "aviso", "reinicio", "ip"].includes(e.tipo) ? "med" : ""}">${esc(e.tipo)}</span> ${esc(e.maquina)} ${esc(e.detalle)}</td></tr>`).join("");
  $("#t-entregas tbody").innerHTML = ex.entregas.map((f) => `<tr><td class="mono">${esc(f.hora.slice(11))}</td><td>${esc(f.alumno)}</td>` +
    `<td>${esc(f.nombre_final)}${f.nombre_original !== f.nombre_final.split("/").slice(1).join("/") ? `<span class="suave"> (${esc(f.nombre_original)})</span>` : ""}</td><td class="num">${esc(f.bytes)}</td></tr>`).join("") ||
    `<tr><td colspan="4" class="suave">Ninguna todavía</td></tr>`;
}

function pintaMaquinas(ex) {
  const grupos = {};
  for (const m of ex.maquinas) (grupos[m.puesto || ""] ??= []).push(m);
  for (const p of Object.keys(ex.puestos)) grupos[p] ??= [];
  const claves = Object.keys(grupos).sort((a, b) => (a === "") - (b === "") || a.localeCompare(b, "es", {numeric: true}));
  let h = "";
  for (const p of claves) {
    const al = ex.puestos[p];
    const nombre = p === "" ? "Sin asignar" : `Puesto ${esc(p)} · ` + (al ? `<a href="#" data-alumno="${esc(p)}">${esc(al.carpeta)}</a>` : `<a href="#" data-alumno="${esc(p)}">(sin alumno)</a>`);
    const vmsP = grupos[p].filter((m) => m.tipo === "vm");
    const fin = vmsP.length && vmsP.every((m) => m.finalizada);
    const botonP = p === "" || !vmsP.length ? "" : fin
      ? `<span class="etiq">finalizado</span> <button class="mini sec" data-reanudar-puesto="${esc(p)}">Reanudar</button>`
      : `<button class="mini sec" data-finalizar-puesto="${esc(p)}" title="Última recogida de sus VM y dejar de vigilarlas: para el alumno que ha terminado">Finalizar puesto</button>`;
    h += `<tr class="puesto"><th colspan="6">${nombre}</th><th class="acc">${botonP}</th></tr>`;
    const orden = {anfitrion: 0, srv: 1, cli: 2, vm: 3};
    for (const m of grupos[p].sort((a, b) => (orden[a.papel] ?? 9) - (orden[b.papel] ?? 9))) {
      const vm = m.tipo === "vm";
      const linea = !vm || m.finalizada ? `<span class="suave">—</span>` : `<span class="etiq ${m.en_linea ? "ok" : "mal"}">${m.en_linea ? "sí" : "no"}</span> <span class="suave">${hace(m.segundos_aviso)}</span>` +
        (m.aviso_red ? `<br><span class="etiq mal" title="${esc(m.aviso_red)}">NAT u otra red</span>` : "");
      let [cl, txt] = ESTADOS_SSH[m.estado_ssh] || ["", m.recogiendo ? "…" : "pendiente"];
      if (m.finalizada) [cl, txt] = ["", "finalizada " + m.finalizada.slice(11, 16)];
      else if (m.finalizando) [cl, txt] = ["med", "finalizando…"];
      const rec = !vm ? `<span class="suave">—</span>` : `<span class="etiq ${cl}" title="${esc(m.ultimo_error)}">${esc(txt)}</span>` +
        (m.recogiendo ? ` <span class="suave">recogiendo…</span>` : "") +
        `<br><span class="suave">${m.ultima_recogida ? "última " + esc(m.ultima_recogida.slice(11)) : ""}${m.ultimo_cambio ? " · cambio " + esc(m.ultimo_cambio.slice(11)) : ""}</span>` +
        (m.ultimo_error && !m.finalizada ? `<br><span class="suave" style="color:var(--rojo)">${esc(m.ultimo_error)}</span>` : "") +
        (m.finalizar_fallida ? `<br><span class="suave" style="color:var(--rojo)">No se ha podido finalizar: falló la recogida final</span>` : "");
      const avisoNombre = m.alumno_declarado && al && m.alumno_declarado !== al.carpeta ? ` <span class="etiq med" title="La máquina dice otro alumno">dice ${esc(m.alumno_declarado)}</span>` : "";
      h += `<tr><td><b>${esc(m.papel)}</b> ${esc(m.hostname)}${avisoNombre}<br><span class="suave">${esc(m.sistema)}</span></td>` +
        `<td class="mono">${esc(m.ip)}<br>${esc(m.mac)}</td><td>${linea}</td><td>${rec}</td>` +
        `<td class="num">${vm ? (m.reinicios ? `<span class="etiq med">${m.reinicios}</span>` : 0) : ""}</td><td class="num">${m.entregas || ""}</td>` +
        `<td class="acc">${vm ? `<button class="mini" data-recoger="${m.id}">Recoger</button> <button class="mini sec" data-detalle="${m.id}">Detalle</button> ` +
          (m.finalizada ? `<button class="mini sec" data-reanudar="${m.id}">Reanudar</button> ` : m.finalizando ? "" : `<button class="mini sec" data-finalizar="${m.id}">Finalizar</button> `) : ""}` +
        `<button class="mini sec" data-editar="${m.id}">Editar</button>` +
        (m.estado_ssh === "clave-cambiada" ? ` <button class="mini peligro" data-clave="${m.id}">Aceptar clave nueva</button>` : "") + `</td></tr>`;
    }
    if (!grupos[p].length) h += `<tr><td colspan="7" class="suave">Sin máquinas</td></tr>`;
  }
  $("#t-maquinas tbody").innerHTML = h || `<tr><td colspan="7" class="suave">Todavía no hay altas.</td></tr>`;
}

let firmaSelects = "";
function pintaSelects() {
  const firma = JSON.stringify([E.perfiles, E.examenes.map((x) => x.id)]);
  if (firma === firmaSelects) return;
  firmaSelects = firma;
  const ops = E.perfiles.map((p) => `<option>${esc(p)}</option>`).join("");
  $("#c-perfil").innerHTML = `<option value="">(ninguno: solo terminales e historial)</option>` + ops;
  if (E.perfiles.length) $("#c-perfil").value = E.perfiles[0];
  $("#c-importar").innerHTML = `<option value="">No</option>` + E.examenes.map((x) => `<option value="${esc(x.id)}">${esc(x.nombre)} (${esc(x.creado)})</option>`).join("");
  const actual = $("#p-lista").value;
  $("#p-lista").innerHTML = `<option value="">— perfil nuevo —</option>` + ops;
  $("#p-lista").value = E.perfiles.includes(actual) ? actual : (E.perfiles[0] || "");
  if (!$("#p-texto").value && $("#p-lista").value) cargaPerfil($("#p-lista").value);
}

function pintaExamenes() {
  $("#t-examenes tbody").innerHTML = E.examenes.map((x) => `<tr><td>${esc(x.nombre)} ${x.activo ? '<span class="etiq ok">abierto</span>' : ""}</td>` +
    `<td>${esc(x.creado)}</td><td>${esc(x.terminado)}</td><td class="acc">${x.activo ? "" : `<button class="mini" data-activar="${esc(x.id)}">Abrir</button> `}` +
    `<a class="boton mini sec" href="api/descargar?id=${encodeURIComponent(x.id)}">Descargar ZIP</a>` +
    `${x.activo ? "" : ` <button class="mini peligro" data-borrar-examen="${esc(x.id)}">Borrar</button>`}</td></tr>`).join("") ||
    `<tr><td colspan="4" class="suave">Ninguno</td></tr>`;
  $("#cerrar-examen").classList.toggle("oculto", !E.examen);
  const ex = E.examen;
  $("#p-uso").textContent = ex ? `El examen abierto usa: ${ex.perfil || "(ninguno)"}` : "";
}

function pintaAyuda() {
  const b = E.buzon;
  $("#a-buzon").innerHTML = !b.disponible ? `<span class="etiq med">no disponible</span> El buzón Samba solo funciona con Sauron en Linux.` : b.preparado ? `<span class="etiq ok">preparado</span> recurso <b>${esc(b.recurso)}</b>, usuario <b>${esc(b.usuario)}</b>, contraseña <b>${esc(b.clave || "(no guardada: vuelve a ejecutar preparar_pc.sh)")}</b> · carpeta ${esc(b.carpeta)}`
    : `<span class="etiq mal">no preparado</span> (ejecuta <code>sudo ./preparar_pc.sh</code>)`;
  $("#a-clave").textContent = E.clave_publica;
  const o = E.openssh_windows;
  $("#a-openssh").innerHTML = o ? `<span class="etiq ok">descargado</span> ${esc(o.fecha)}, ${Math.round(o.bytes / 1048576)} MB` : `<span class="etiq med">no descargado</span>`;
  $("#a-datos").textContent = E.datos;
}

async function refrescar() {
  try {
    E = await api("api/estado");
    pinta();
  } catch (e) { console.error(e); }
}

// ---------------------------------------------------------------- diálogo

function dialogo(titulo, html, conOk = true, textoOk = "Aceptar") {
  $("#dlg-titulo").textContent = titulo;
  $("#dlg-cuerpo").innerHTML = html;
  $("#dlg-ok").classList.toggle("oculto", !conOk);
  $("#dlg-ok").textContent = textoOk;
  const d = $("#dlg");
  d.returnValue = "";
  d.showModal();
  return new Promise((res) => d.addEventListener("close", () => res(d.returnValue === "ok"), {once: true}));
}

async function borraExamen(id) {
  const x = E.examenes.find((e) => e.id === id);
  if (!x) return;
  const ok = await dialogo(`Borrar el examen ${x.nombre}`,
    `<p class="msg aviso">Se borran del todo sus evidencias, entregas y registros, y <b>no queda copia</b>. ` +
    `Si lo vas a necesitar, descarga antes el ZIP.</p>` +
    `<label>Escribe el nombre del examen para confirmarlo<input id="d-conf" autocomplete="off" placeholder="${esc(x.nombre)}"></label>`);
  if (!ok) return;
  const r = await accion("api/examen/borrar", {id, confirmacion: $("#d-conf").value});
  if (r) mensaje(`Examen ${x.nombre} borrado`);
}

async function editaAlumno(p) {
  const al = E.examen.puestos[p] || {};
  const ok = await dialogo(`Alumno del puesto ${p}`, `<div class="rejilla"><div><label>Primer apellido<input id="d-ap" value="${esc(al.apellido)}"></label></div>` +
    `<div><label>Nombre<input id="d-no" value="${esc(al.nombre)}"></label></div></div><p class="suave">Las evidencias de sus máquinas pasan a la carpeta nueva. Déjalo vacío para quitar el alumno del puesto.</p>`);
  if (ok) accion("api/alumno", {puesto: p, apellido: $("#d-ap").value, nombre: $("#d-no").value});
}

async function editaMaquina(id) {
  const m = E.examen.maquinas.find((x) => x.id === id);
  const papeles = ["srv", "cli", "vm", "anfitrion"].map((p) => `<option ${p === m.papel ? "selected" : ""}>${p}</option>`).join("");
  const ok = await dialogo(`Máquina ${m.hostname} (${m.ip})`, `<div class="rejilla"><div><label>Puesto<input id="d-pu" value="${esc(m.puesto)}"></label></div>` +
    `<div><label>Papel<select id="d-pa">${papeles}</select></label></div><div><label>IP<input id="d-ip" value="${esc(m.ip)}"></label></div></div>` +
    `<p><label class="casilla"><input type="checkbox" id="d-borrar"> Quitar esta máquina de la lista (sus evidencias se conservan)</label></p>`);
  if (!ok) return;
  if ($("#d-borrar").checked) return accion("api/maquina/borrar", {id});
  accion("api/maquina/editar", {id, puesto: $("#d-pu").value, papel: $("#d-pa").value, ip: $("#d-ip").value});
}

async function detalle(id) {
  try {
    const d = await api("api/maquina?id=" + encodeURIComponent(id));
    const m = d.maquina;
    const datos = ["puesto", "papel", "hostname", "ip", "mac", "sistema", "so", "usuario_ssh", "alta", "realta", "ultimo_aviso", "uptime", "boot_id", "reinicios", "puerto_ssh", "carpeta", "finalizada"]
      .map((k) => `<tr><th>${k}</th><td class="mono">${esc(m[k])}</td></tr>`).join("");
    const ips = (m.ips_anteriores || []).map((x) => `${esc(x[0])}: ${esc(x[1])}`).join("<br>");
    dialogo(`${m.papel} ${m.hostname}`, `<div class="dos"><div><table>${datos}</table>${ips ? `<p><b>IP anteriores</b><br>${ips}</p>` : ""}` +
      `<p><button type="button" class="mini sec" data-carpeta="${esc(m.carpeta)}">Abrir su carpeta</button></p></div>` +
      `<div><h3>Recogidas</h3><pre class="lineas">${esc(d.recogidas.join("\n"))}</pre></div></div>` +
      `<h3>Últimos cambios (cambios.csv)</h3><pre class="lineas">${esc(d.cambios.join("\n")) || "Ninguno todavía"}</pre>`, false);
  } catch (e) { mensaje(e.message, "error"); }
}

async function finalizar(datos, quien) {
  const ok = await dialogo(`Finalizar ${quien}`, `<p>Para el alumno que ya ha terminado: se hace una <b>última recogida</b> y, si sale bien, ` +
    `queda <b>finalizada</b>: no se recoge más, no cuenta como fallo y la recogida final del examen se la salta. Se puede deshacer con «Reanudar».</p>` +
    `<p><label class="casilla"><input type="checkbox" id="d-forzar"> Finalizar sin recogida (la máquina ya está apagada y su última recogida fue buena)</label></p>`);
  if (!ok) return;
  const forzar = $("#d-forzar").checked;
  const r = await accion("api/maquina/finalizar", {...datos, forzar});
  if (r) mensaje(forzar ? "Finalizada" : `Recogida final lanzada en ${r.maquinas} máquina(s): quedarán finalizadas si sale bien`);
}

// ---------------------------------------------------------------- perfiles

async function cargaPerfil(nombre) {
  $("#p-nombre").value = nombre || "";
  if (!nombre) { $("#p-texto").value = PERFIL_NUEVO; return; }
  try { $("#p-texto").value = (await api("api/perfil?nombre=" + encodeURIComponent(nombre))).texto; }
  catch (e) { mensaje(e.message, "error"); }
}
const PERFIL_NUEVO = "[perfil]\ndescripcion = \n\n[ficheros]\n/etc/hosts\n\n[ordenes]\nred = ip -br address; ip route\nservicios = systemctl list-units --type=service --state=running --no-pager\n";

// ---------------------------------------------------------------- eventos

document.addEventListener("click", async (ev) => {
  const t = ev.target.closest("[data-opcion],[data-recoger],[data-detalle],[data-editar],[data-clave],[data-alumno],[data-activar],[data-borrar-examen],[data-carpeta]," +
    "[data-finalizar],[data-finalizar-puesto],[data-reanudar],[data-reanudar-puesto]");
  if (!t) return;
  ev.preventDefault();
  const ex = E && E.examen;
  if (t.dataset.opcion) {
    const k = t.dataset.opcion;
    const actual = k === "buzon_abierto" ? (ex[k] && E.buzon.abierto) : ex[k];
    accion("api/examen/opcion", {[k]: !actual});
  } else if (t.dataset.recoger) {
    const r = await accion("api/recoger", {id: t.dataset.recoger});
    if (r && !r.lanzadas) mensaje("Esa máquina ya se está recogiendo", "aviso");
  } else if (t.dataset.detalle) detalle(t.dataset.detalle);
  else if (t.dataset.editar) editaMaquina(t.dataset.editar);
  else if (t.dataset.clave) accion("api/maquina/aceptar_clave", {id: t.dataset.clave});
  else if (t.dataset.alumno) editaAlumno(t.dataset.alumno);
  else if (t.dataset.borrarExamen) borraExamen(t.dataset.borrarExamen);
  else if (t.dataset.finalizar) { const m = ex.maquinas.find((x) => x.id === t.dataset.finalizar); finalizar({id: m.id}, `la máquina ${m.hostname}`); }
  else if (t.dataset.finalizarPuesto) finalizar({puesto: t.dataset.finalizarPuesto}, `el puesto ${t.dataset.finalizarPuesto}`);
  else if (t.dataset.reanudar) accion("api/maquina/reanudar", {id: t.dataset.reanudar});
  else if (t.dataset.reanudarPuesto) accion("api/maquina/reanudar", {puesto: t.dataset.reanudarPuesto});
  else if (t.dataset.activar) { await accion("api/examen/activar", {id: t.dataset.activar}); location.hash = "#examen"; }
  else if ("carpeta" in t.dataset) accion("api/abrir_carpeta", {sub: t.dataset.carpeta});
});

$("#f-crear").addEventListener("submit", (ev) => {
  ev.preventDefault();
  accion("api/examen/crear", {nombre: $("#c-nombre").value, perfil: $("#c-perfil").value, importar: $("#c-importar").value}, "Creando el examen…");
});
$("#intervalo").addEventListener("change", () => accion("api/examen/opcion", {intervalo: Number($("#intervalo").value)}));
$("#ip-anuncio").addEventListener("change", (e) => { ipAnuncio = e.target.value; localStorage.setItem("sauron-ip", ipAnuncio); pinta(); });
$("#recoger-todas").addEventListener("click", async () => {
  const r = await accion("api/recoger", {});
  if (r) mensaje(`Recogida lanzada en ${r.lanzadas} máquina(s)`);
});
$("#terminar").addEventListener("click", async () => {
  const ok = await dialogo("Terminar el examen", "<p>Se cierran el registro y el buzón, se para la recogida periódica y se hace una <b>recogida final</b> de todas las VM. Puede tardar unos minutos.</p>");
  if (!ok) return;
  const r = await accion("api/examen/terminar", {}, "Recogida final en curso…");
  if (r) mensaje(r.fallos.length ? `Examen terminado. Sin recogida final correcta: ${r.fallos.join(", ")}` : `Examen terminado: recogida final correcta en ${r.lanzadas} VM.`, r.fallos.length ? "aviso" : "ok");
});
$("#reanudar").addEventListener("click", () => accion("api/examen/reanudar", {}));
$("#cerrar-examen").addEventListener("click", async () => {
  if (await dialogo("Cerrar el examen", "<p>El examen deja de estar abierto (sus datos se conservan y se puede volver a abrir). Se cierra el servicio de registro.</p>")) {
    await accion("api/examen/cerrar", {}); location.hash = "#examen";
  }
});
$("#p-lista").addEventListener("change", (e) => cargaPerfil(e.target.value));
$("#p-guardar").addEventListener("click", async () => {
  const r = await accion("api/perfil/guardar", {nombre: $("#p-nombre").value, texto: $("#p-texto").value});
  if (r) { mensaje("Perfil guardado"); firmaSelects = ""; await refrescar(); $("#p-lista").value = $("#p-nombre").value; }
});
$("#p-borrar").addEventListener("click", async () => {
  const n = $("#p-lista").value;
  if (n && await dialogo("Borrar perfil", `<p>¿Borrar el perfil ${esc(n)}?</p>`)) { await accion("api/perfil/borrar", {nombre: n}); $("#p-texto").value = ""; }
});
$("#apagar").addEventListener("click", async () => {
  const activa = E && E.examen && E.examen.recogida_activa;
  if (!await dialogo("Apagar Sauron", activa ? "<p><b>La recogida periódica está activa.</b> Si apagas Sauron se para la recogida y se cierran el registro y el buzón.</p>" : "<p>Se cierran el panel, el registro y el buzón.</p>")) return;
  await api("api/salir", {}).catch(() => {});
  document.body.innerHTML = "<main><div class='panel'><h1>Sauron apagado</h1><p>Ya puedes cerrar esta pestaña.</p></div></main>";
});

// ---------------------------------------------------------------- menú Ayuda, Acerca de y Actualizar

function cierraMenu() {
  $("#submenu-ayuda").classList.add("oculto");
  $("#menu-ayuda .menu-boton").setAttribute("aria-expanded", "false");
}
$("#menu-ayuda .menu-boton").addEventListener("click", (ev) => {
  ev.stopPropagation();
  const abrir = $("#submenu-ayuda").classList.contains("oculto");
  $("#submenu-ayuda").classList.toggle("oculto", !abrir);
  ev.currentTarget.setAttribute("aria-expanded", String(abrir));
  if (abrir) $("#submenu-ayuda [role=menuitem]").focus();
});
document.addEventListener("click", (ev) => { if (!ev.target.closest("#menu-ayuda")) cierraMenu(); });
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && !$("#submenu-ayuda").classList.contains("oculto")) { cierraMenu(); $("#menu-ayuda .menu-boton").focus(); }
});
$("#submenu-ayuda").addEventListener("click", (ev) => { if (ev.target.closest("[role=menuitem]")) cierraMenu(); });

let ultimaConsulta = null;  // última respuesta de /api/actualizacion

function textoVersion(r) {
  if (!r.activada) return `Comprobación al arrancar desactivada (<code>buscar_actualizaciones = no</code> en configuracion.ini).`;
  if (r.error) return `${esc(r.error)}.`;
  return r.hay_nueva ? `Hay una versión nueva: la <b>${esc(r.ultima)}</b> (tienes la ${esc(r.actual)}).` : `Tienes la última versión (${esc(r.actual)}).`;
}

async function compruebaVersion(forzar = false) {
  try { ultimaConsulta = await api("api/actualizacion" + (forzar ? "?forzar=1" : "")); }
  catch (e) { if (forzar) mensaje(e.message, "error"); return null; }
  const r = ultimaConsulta;
  $("#m-nueva").classList.toggle("oculto", !r.hay_nueva);
  if (r.hay_nueva) avisoVersion(r);
  return r;
}

function avisoVersion(r) {
  let descartada = "";
  try { descartada = sessionStorage.getItem("sauron-version-descartada") || ""; } catch (e) { /* sin almacenamiento */ }
  if (descartada === r.ultima) return;
  const aviso = $("#aviso-version");
  aviso.innerHTML = `<b>Hay una versión nueva de Sauron: la ${esc(r.ultima)}</b> (tienes la ${esc(r.actual)}).
    <a href="${esc(r.novedades)}" target="_blank" rel="noopener">Ver las novedades</a>
    <div class="acciones"><button type="button" class="mini" id="aviso-actualizar">Actualizar…</button>
    <button type="button" class="mini sec" id="aviso-luego">Más tarde</button></div>`;
  aviso.classList.remove("oculto");
  $("#aviso-luego").onclick = () => {
    aviso.classList.add("oculto");
    try { sessionStorage.setItem("sauron-version-descartada", r.ultima); } catch (e) { /* sin almacenamiento */ }
  };
  $("#aviso-actualizar").onclick = () => actualizar();
}

async function acercaDe() {
  let a;
  try { a = await api("api/acerca"); } catch (e) { mensaje(e.message, "error"); return; }
  const r = ultimaConsulta;
  const ok = await dialogo("Acerca de Sauron", `<p>Recogida de evidencias en exámenes prácticos: altas de las VM, recogida por SSH con la hora de cada cambio y buzón de entregas.</p>
    <dl class="acerca"><dt>Versión</dt><dd><b>${esc(a.version)}</b></dd>
    <dt>Autor</dt><dd>José Antonio Jiménez Castillo, Departamento de Informática del IES Rosa Chacel (Madrid)</dd>
    <dt>Licencia</dt><dd>Creative Commons BY-NC-SA 4.0 (LICENCIA.txt)</dd>
    <dt>Sistema</dt><dd>${esc(a.sistema)} · Python ${esc(a.python)}</dd>
    <dt>Carpeta</dt><dd class="mono">${esc(a.carpeta)}</dd>
    <dt>Versiones</dt><dd><a href="${esc(a.descargas)}" target="_blank" rel="noopener">${esc(a.repositorio)}</a></dd>
    ${r ? `<dt>Estado</dt><dd>${textoVersion(r)}</dd>` : ""}</dl>`, true, "Buscar actualizaciones");
  if (ok) actualizar();
}

/** Ayuda > Actualizar: consulta GitHub y, si hay versión nueva, la descarga, se apaga, la instala y vuelve a arrancar. */
async function actualizar() {
  $("#espera").textContent = "Consultando GitHub…";
  $("#espera").classList.remove("oculto");
  const r = await compruebaVersion(true);
  $("#espera").classList.add("oculto");
  if (!r) return;
  if (!r.hay_nueva) {
    await dialogo("Actualizar Sauron", `<p>${textoVersion(r)}</p>` +
      (r.error ? `<p>Puedes descargarla a mano desde <a href="${esc(r.descargas)}" target="_blank" rel="noopener">GitHub</a>.</p>` : ""), false);
    return;
  }
  const ex = E && E.examen;
  const enMarcha = ex && !ex.terminado && (ex.registro_abierto || ex.recogida_activa || ex.buzon_abierto);
  const ok = await dialogo(`Actualizar a Sauron ${r.ultima}`, `<p>Tienes la ${esc(r.actual)}. <a href="${esc(r.novedades)}" target="_blank" rel="noopener">Novedades de la ${esc(r.ultima)}</a></p>
    <p>Sauron descargará la versión nueva de GitHub, se apagará unos segundos, la instalará en su misma carpeta y volverá a abrirse en esta pestaña.</p>
    <ul><li>Los datos (exámenes, evidencias, perfiles, clave SSH) <b>no se tocan</b>.</li>
    <li>Antes se guarda una copia del programa actual en DATOS/COPIAS_PROGRAMA, por si hubiera que volver atrás.</li>
    <li>No cierres la ventana de Sauron (la terminal) mientras tanto.</li></ul>` +
    (enMarcha ? `<p class="msg error">Hay un examen en marcha. Termínalo, o cierra el registro, la recogida y el buzón, antes de actualizar.</p>` : ""),
    !enMarcha, "Actualizar ahora");
  if (!ok) return;
  const capa = $("#actualizando");
  const muestra = (h) => { $("#actualizando-caja").innerHTML = h; capa.classList.remove("oculto"); };
  muestra(`<h2>Descargando Sauron ${esc(r.ultima)}…</h2><p class="suave">Unos segundos, según la conexión.</p>`);
  try { await api("api/actualizar", {}); } catch (e) { capa.classList.add("oculto"); mensaje(e.message, "error"); return; }
  muestra(`<h2>Instalando Sauron ${esc(r.ultima)}…</h2><p>Sauron se ha apagado para instalar la versión nueva y volverá a abrirse aquí en unos segundos.</p>
    <p class="suave">No cierres la ventana de Sauron (la terminal) mientras tanto.</p>`);
  const aMano = `<p>Puedes descargarla e instalarla a mano desde <a href="${esc(r.descargas)}" target="_blank" rel="noopener">GitHub</a>.</p>`;
  const inicio = Date.now();
  let apagado = false;
  const espera = async () => {
    try {
      const v = await (await fetch("api/estado", {cache: "no-store"})).json();
      if (v.version === r.ultima) { location.reload(); return; }
      if (apagado && v.version) {  // ha vuelto a arrancar, pero con la versión de antes
        muestra(`<h2>No se ha podido actualizar</h2><p>Sauron ha vuelto a arrancar con la versión ${esc(v.version)}. En la ventana de Sauron se explica el motivo.</p>${aMano}
          <p><button type="button" onclick="location.reload()">Volver al panel</button></p>`);
        return;
      }
    } catch (e) { apagado = true; }
    if (Date.now() - inicio > 180000) {
      muestra(`<h2>Sauron no ha vuelto a arrancar</h2><p>Ábrelo desde su icono: si la instalación terminó, ya será la versión ${esc(r.ultima)}. En la ventana de Sauron se explica qué ha pasado.</p>${aMano}`);
      return;
    }
    setTimeout(espera, 1500);
  };
  setTimeout(espera, 1500);
}

$("#m-acerca").addEventListener("click", acercaDe);
$("#b-openssh").addEventListener("click", async () => {
  const r = await accion("api/openssh/descargar", {}, "Descargando OpenSSH para Windows de GitHub…");
  if (r) mensaje("OpenSSH para Windows descargado: las VM sin internet lo tomarán de este PC");
});
$("#m-actualizar").addEventListener("click", actualizar);

vista();
refrescar();
compruebaVersion();
setInterval(() => { if (!$("#dlg").open && $("#actualizando").classList.contains("oculto")) refrescar(); }, 3000);

// ---------------------------------------------------------------- red aislada
$("#f-red").addEventListener("submit", (ev) => {
  ev.preventDefault();
  accion("api/red/arrancar", {interfaz: $("#red-if").value, red: $("#red-red").value, cable_desconectado: $("#red-cable").checked},
    "Comprobando que no hay otro servidor DHCP y arrancando…").then((r) => { if (r) { $("#red-cable").checked = false; mensaje("Red aislada en marcha"); } });
});
document.querySelectorAll("[data-internet]").forEach((b) => b.addEventListener("click", () => {
  const datos = {modo: b.dataset.internet, dominios: $("#red-dominios").value};
  accion("api/red/internet", datos, "Aplicando…").then((r) => { if (r) delete $("#red-dominios").dataset.editado; });
}));
$("#red-dominios").addEventListener("input", (e) => { e.target.dataset.editado = "1"; });
$("#red-aplicar").addEventListener("click", () => {
  accion("api/red/internet", {modo: "dominios", dominios: $("#red-dominios").value}, "Aplicando…")
    .then((r) => { if (r) { delete $("#red-dominios").dataset.editado; mensaje("Internet: solo los dominios permitidos"); } });
});
$("#red-sondear").addEventListener("click", async () => {
  const r = await accion("api/red/sondear", {}, "Buscando otros servidores DHCP…");
  if (r) mensaje(r.otros.length ? `Hay ${r.otros.length} servidor(es) DHCP más en la red: mira los avisos` : "No hay ningún otro servidor DHCP en la red del aula", r.otros.length ? "aviso" : "ok");
});
$("#red-parar").addEventListener("click", async () => {
  if (await dialogo("Parar el DHCP", "<p>Los equipos del aula dejarán de recibir IP de este PC y pierden internet. Las IP ya dadas les duran unas horas. Para volver a la red del centro, conecta después el cable de subida del switch.</p>")) {
    accion("api/red/parar", {});
  }
});
