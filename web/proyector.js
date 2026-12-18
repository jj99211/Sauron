"use strict";
// Vista proyector: solo lo que necesita el alumnado (orden de alta y buzón), en grande. Se refresca sola.
const $ = (s) => document.querySelector(s);
const ver = (s, si) => $(s).classList.toggle("oculto", !si);

function hora() {
  $("#hora").textContent = new Date().toLocaleTimeString("es-ES", {hour: "2-digit", minute: "2-digit"});
}

async function refrescar() {
  let d;
  try {
    const r = await fetch("api/proyector", {cache: "no-store"});
    if (r.status === 401) { document.body.innerHTML = "<main><p>Abre la vista proyector desde el panel de Sauron.</p></main>"; return; }
    d = await r.json();
  } catch (e) { return; }  // Sauron apagado o reiniciando: se deja lo último
  const ex = d.examen;
  ver("#s-sin", !ex);
  ["#s-registro", "#s-aviso", "#s-buzon"].forEach((s) => ver(s, !!ex));
  if (!ex) { $("#titulo").textContent = "Sauron"; return; }
  $("#titulo").textContent = ex.nombre + (ex.terminado ? " (terminado)" : "");
  // La IP que el profesor ha elegido en el panel (misma web, mismo almacenamiento)
  let ip = localStorage.getItem("sauron-ip") || "";
  if (!d.ips.includes(ip)) ip = d.ips[0] || "IP-DEL-PROFESOR";
  const url = `http://${ip}:${d.puerto_registro}`;
  ver("#registro-abierto", ex.registro_abierto);
  ver("#registro-cerrado", !ex.registro_abierto);
  ver("#s-aviso", ex.registro_abierto);
  $("#orden").textContent = `wget -qO- ${url}/alta | sudo bash`;
  $("#orden-curl").textContent = `curl -s ${url}/alta | sudo bash`;
  $("#orden-win").textContent = `irm ${url}/alta.ps1 | iex`;
  const b = ex.buzon;
  ver("#buzon-abierto", b.abierto);
  ver("#b-linux", b.abierto);
  ver("#buzon-cerrado", !b.abierto);
  if (b.abierto) {
    $("#b-ruta").textContent = `\\\\${ip}\\${b.recurso}`;
    $("#b-usuario").textContent = b.usuario;
    $("#b-clave").textContent = b.clave || "(te la da el profesor)";
    $("#b-linux").textContent = `En Linux: smb://${ip}/${b.recurso} · Los ficheros desaparecen a los pocos segundos: es normal, ya los tiene el profesor.`;
  }
}

$("#completa").addEventListener("click", () => {
  if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(() => {});
});
document.addEventListener("fullscreenchange", () => ver("#completa", !document.fullscreenElement));
hora();
refrescar();
setInterval(hora, 5000);
setInterval(refrescar, 3000);
