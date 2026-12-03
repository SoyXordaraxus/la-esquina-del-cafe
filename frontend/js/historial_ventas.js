// =========================================================
// Pantalla Historial de ventas (ventas.html)
// Usa los endpoints de routes/ventas.py:
//   GET  /api/ventas/historial?fecha=AAAA-MM-DD
//   GET  /api/ventas/resumen?fecha=AAAA-MM-DD      (tarjetas: brutas, deducciones, netas)
//   GET  /api/ventas/{id}
//   GET  /api/ventas/motivos-cancelacion
//   POST /api/ventas/{id}/cancelar   { motivo }
//   POST /api/ventas/{id}/devolver   { motivo, renglones: [{ id_detalle, cantidad }] }
//   GET  /api/ventas/corte?fecha=    y   POST /api/ventas/corte/cerrar { fecha, efectivo_fisico }
//   POST /api/ventas/corte/reabrir { fecha }   (solo Administrador)
// Las cuentas (netas, corte) las hace el backend; aquí solo se pintan.
// =========================================================

const API_VENTAS = `${API_BASE}/api/ventas`;

let ventaPorCancelar = null;   // { id_venta, total }
let ventaPorDevolver = null;   // detalle completo de la venta
let cancelacionEnCurso = false;
let devolucionEnCurso = false;
let corteEnCurso = false;

// RF 7 CA2 / RF 9 CA3 (SRS v1.2): nombres de los estados en pantalla. Solo cambia la etiqueta;
// en la base siguen completada / devolucion_parcial / devuelta / cancelada.
const ESTADOS_VENTA = {
  completada: { texto: "Finalizada", clase: "badge-verde" },
  devolucion_parcial: { texto: "Con devolución", clase: "badge-amarillo" },
  devuelta: { texto: "Con devolución (total)", clase: "badge-gris" },
  cancelada: { texto: "Cancelada", clase: "badge-rojo" },
};

document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("filtro-fecha").value = hoyISO();
  document.getElementById("filtro-fecha").addEventListener("change", e => recargar(e.target.value));
  document.getElementById("btn-hoy").addEventListener("click", () => {
    document.getElementById("filtro-fecha").value = hoyISO();
    recargar(hoyISO());
  });
  document.getElementById("btn-todas").addEventListener("click", () => {
    document.getElementById("filtro-fecha").value = "";
    recargar(null);
  });
  // CP-INT-06: el filtro de estado es local (no recarga del backend ni cambia las tarjetas)
  document.getElementById("filtro-estado").addEventListener("change", () => {
    ventasVisibles = VENTAS_POR_PAGINA;
    pintarVentas();
  });
  document.getElementById("btn-mas-ventas").addEventListener("click", () => {
    ventasVisibles += VENTAS_POR_PAGINA;
    pintarVentas();
  });
  document.getElementById("btn-continuar-cancelacion").addEventListener("click", pedirConfirmacion);
  document.getElementById("btn-continuar-devolucion").addEventListener("click", pedirConfirmacionDevolucion);
  document.getElementById("btn-detalle-devolver").addEventListener("click", () => {
    cerrarModal("modal-detalle-venta");
    if (ventaPorDevolver) abrirDevolucion(ventaPorDevolver.id_venta);
  });
  document.getElementById("btn-cerrar-corte").addEventListener("click", pedirConfirmacionCorte);
  document.getElementById("btn-reabrir-corte").addEventListener("click", pedirConfirmacionReabrir);

  cargarMotivos();
  recargar(hoyISO());
});

/* ---------- Utilidades ---------- */
// "Hoy" es el día del negocio (config.js), no el del navegador
function hoyISO() {
  return hoyNegocioISO();
}

function dinero(n) {
  return "$" + Number(n).toFixed(2);
}

function fechaLegible(iso) {
  if (!iso) return "";
  return fechaHoraNegocio(iso);
}

function esAdministrador() {
  return obtenerUsuario().rol === "Administrador";
}

function admiteCambios(v) {
  return ["completada", "devolucion_parcial"].includes((v.estado || "").toLowerCase());
}

function avisar(texto, tipo = "ok") {
  if (typeof mostrarToast === "function") mostrarToast(texto, tipo, 5000);
}

function mostrarError(idElemento, texto) {
  const el = document.getElementById(idElemento);
  el.textContent = texto;
  el.style.display = texto ? "block" : "none";
}

async function leerJson(resp) {
  try { return await resp.json(); } catch (e) { return {}; }
}

function fechaFiltro() {
  return document.getElementById("filtro-fecha").value || null;
}

function recargar(fecha) {
  cargarVentas(fecha);
  cargarResumen(fecha);
  cargarCorte(fecha || hoyISO());
}

/* ---------- Tarjetas resumen ---------- */
async function cargarResumen(fecha) {
  try {
    const resp = await fetch(fecha ? `${API_VENTAS}/resumen?fecha=${fecha}` : `${API_VENTAS}/resumen`);
    const r = await leerJson(resp);
    if (!resp.ok) throw new Error(mensajeError(r, "No se pudo calcular el resumen.", resp.status));
    document.getElementById("tarjeta-brutas").textContent = dinero(r.brutas);
    document.getElementById("tarjeta-deducciones").textContent = dinero(r.cancelaciones_devoluciones);
    document.getElementById("tarjeta-netas").textContent = dinero(r.netas);
    document.getElementById("tarjeta-tickets").textContent = `${r.tickets} ${r.tickets === 1 ? "ticket" : "tickets"}`;
  } catch (e) {
    mostrarError("error-ventas", mensajeExcepcion(e, "No se pudo calcular el resumen."));
  }
}

/* ---------- Listado ---------- */
// Con fecha el API trae TODAS las ventas del día (las tarjetas siempre suman el día completo);
// la tabla las muestra de 100 en 100 con "Mostrar más" para no pintar cientos de filas de golpe.
const VENTAS_POR_PAGINA = 100;
let ventasCargadas = [];
let ventasVisibles = VENTAS_POR_PAGINA;

async function cargarVentas(fecha) {
  const cuerpo = document.getElementById("tabla-ventas-body");
  mostrarError("error-ventas", "");
  const url = fecha ? `${API_VENTAS}/historial?fecha=${fecha}` : `${API_VENTAS}/historial`;

  let ventas;
  try {
    const resp = await fetch(url);
    if (!resp.ok) throw new Error(mensajeError(await leerJson(resp), "No se pudo cargar el historial.", resp.status));
    ventas = await resp.json();
  } catch (e) {
    cuerpo.innerHTML = `<tr><td colspan="7" class="vacio">Sin datos</td></tr>`;
    mostrarError("error-ventas", mensajeExcepcion(e, "No se pudo cargar el historial."));
    return;
  }

  ventasCargadas = ventas;
  ventasVisibles = VENTAS_POR_PAGINA;
  if (!ventas.length) {
    document.getElementById("ventas-paginacion").style.display = "none";
    cuerpo.innerHTML = `<tr><td colspan="7" class="vacio">No hay ventas registradas${fecha ? " en esta fecha" : ""}.</td></tr>`;
    return;
  }
  pintarVentas();
}

// Ventas ya cargadas que coinciden con el estado elegido ("" = todas)
function ventasFiltradas() {
  const estado = document.getElementById("filtro-estado").value;
  return estado ? ventasCargadas.filter(v => (v.estado || "").toLowerCase() === estado) : ventasCargadas;
}

function pintarVentas() {
  const cuerpo = document.getElementById("tabla-ventas-body");
  const filtradas = ventasFiltradas();
  const total = filtradas.length;
  const visibles = filtradas.slice(0, ventasVisibles);
  const pag = document.getElementById("ventas-paginacion");
  pag.style.display = total > VENTAS_POR_PAGINA ? "flex" : "none";
  document.getElementById("ventas-contador").textContent = `Mostrando ${visibles.length} de ${total} ventas`;
  document.getElementById("btn-mas-ventas").style.display = visibles.length < total ? "" : "none";
  if (!total) {
    cuerpo.innerHTML = `<tr><td colspan="7" class="vacio">No hay ventas con este estado.</td></tr>`;
    return;
  }

  cuerpo.innerHTML = visibles.map(v => {
    const estado = (v.estado || "").toLowerCase();
    const anulada = estado === "cancelada" || estado === "devuelta";
    const productos = v.detalles.length
      ? v.detalles.map(d => `${d.cantidad} × ${escaparHtml(d.nombre)}${d.cantidad_devuelta ? ` <small>(devueltos: ${d.cantidad_devuelta})</small>` : ""}`).join("<br>")
      : "—";
    const info = ESTADOS_VENTA[estado] || { texto: v.estado, clase: "badge-gris" };
    const badge = `<span class="badge ${info.clase}">${escaparHtml(info.texto)}</span>`;
    const neto = v.total_devuelto > 0 && estado !== "cancelada"
      ? `<span class="neto-sub">Neto ${dinero(v.total_neto)}</span>` : "";
    // SRS v1.3 RF 9: «Devolver» en Finalizada y Con devolución; «Cancelar» solo en Finalizada.
    const acciones = (admiteCambios(v) && esAdministrador())
      ? `<button type="button" class="btn btn-secundario" onclick="abrirDevolucion(${v.id_venta})">Devolver</button>${estado === "completada"
        ? `
         <button type="button" class="btn btn-peligro" onclick="abrirCancelacion(${v.id_venta}, ${v.total_neto})">Cancelar</button>` : ""}`
      : "";
    return `
      <tr class="${anulada ? "fila-cancelada" : ""}">
        <td>#${v.id_venta}</td>
        <td>${fechaLegible(v.fecha)}</td>
        <td>${productos}</td>
        <td>${escaparHtml(v.forma_pago)}</td>
        <td class="total">${dinero(v.total)}${neto}</td>
        <td>${badge}</td>
        <td><div class="acciones acciones-botones">
          <button type="button" class="btn btn-secundario" onclick="verDetalle(${v.id_venta})">Ver</button>
          ${acciones}
        </div></td>
      </tr>`;
  }).join("");
}

/* ---------- Detalle (RF 3) ---------- */
async function obtenerVenta(idVenta) {
  const resp = await fetch(`${API_VENTAS}/${idVenta}`);
  const v = await leerJson(resp);
  if (!resp.ok) throw new Error(mensajeError(v, "No se pudo obtener la venta.", resp.status));
  return v;
}

async function verDetalle(idVenta) {
  let v;
  try {
    v = await obtenerVenta(idVenta);
  } catch (e) {
    mostrarError("error-ventas", mensajeExcepcion(e, "No se pudo obtener la venta."));
    return;
  }
  ventaPorDevolver = v;

  const info = ESTADOS_VENTA[(v.estado || "").toLowerCase()] || { texto: v.estado };
  document.getElementById("detalle-titulo").textContent = `Venta #${v.id_venta} · ${info.texto}`;
  const productos = v.detalles.map(d =>
    `<li>${d.cantidad} × ${escaparHtml(d.nombre)} a ${dinero(d.precio_unitario)} = ${dinero(d.subtotal)}` +
    `${d.cantidad_devuelta ? ` · <strong>devueltos: ${d.cantidad_devuelta}</strong>` : ""}</li>`).join("");
  const insumos = (v.insumos_consumidos || []).map(i => {
    const lotes = (i.lotes || []).map(l => `lote ${escaparHtml(l.codigo_lote)}: ${l.cantidad}`).join(", ");
    return `<li>${escaparHtml(i.insumo)}: ${i.cantidad} ${escaparHtml(i.unidad || "")}${lotes ? ` <small>(${lotes})</small>` : ""}</li>`;
  }).join("");
  const devuelto = v.total_devuelto > 0
    ? `<p>Devuelto: ${dinero(v.total_devuelto)} · <strong>Neto: ${dinero(v.total_neto)}</strong></p>` : "";

  document.getElementById("detalle-cuerpo").innerHTML = `
    <p>${fechaLegible(v.fecha)} · Atendió: ${escaparHtml(v.usuario)}</p>
    <p><strong>Productos</strong></p>
    <ul class="detalle-lista">${productos || "<li>Sin detalle</li>"}</ul>
    <p><strong>Insumos descontados</strong></p>
    <ul class="detalle-lista">${insumos || "<li>Sin movimientos de inventario</li>"}</ul>
    <p>Forma de pago: ${escaparHtml(v.forma_pago)} · Recibido: ${dinero(v.monto_recibido)} · Cambio: ${dinero(v.cambio)}</p>
    <p><strong>Total: ${dinero(v.total)}</strong></p>
    ${devuelto}`;
  document.getElementById("btn-detalle-devolver").style.display = (admiteCambios(v) && esAdministrador()) ? "" : "none";
  abrirModal("modal-detalle-venta");
}

/* ---------- Motivos (catálogo, RNF 5) ---------- */
async function cargarMotivos() {
  let motivos = ["Error de captura", "Devolución del cliente", "Producto en mal estado"];
  try {
    const resp = await fetch(`${API_VENTAS}/motivos-cancelacion`);
    if (resp.ok) motivos = await resp.json();
  } catch (e) { /* se usan los de respaldo */ }
  const opciones = motivos.map(m => `<option value="${escaparHtml(m)}">${escaparHtml(m)}</option>`).join("");
  document.getElementById("motivo-cancelacion").innerHTML = opciones;
  document.getElementById("motivo-devolucion").innerHTML = opciones;
}

/* ---------- Cancelación (RF 9 + M1 de RF 14) ---------- */
function abrirCancelacion(idVenta, total) {
  if (!esAdministrador()) return;
  ventaPorCancelar = { id_venta: idVenta, total };
  document.getElementById("cancelar-resumen").textContent = `Venta #${idVenta} por ${dinero(total)}.`;
  document.getElementById("motivo-cancelacion").selectedIndex = 0;
  mostrarError("error-cancelacion", "");
  abrirModal("modal-cancelar-venta");
}

function pedirConfirmacion() {
  if (!ventaPorCancelar) return;
  const motivo = document.getElementById("motivo-cancelacion").value;
  cerrarModal("modal-cancelar-venta");
  mostrarConfirmacion({
    titulo: "Cancelar venta",
    mensaje: `¿Está seguro de que desea cancelar la venta #${ventaPorCancelar.id_venta} por ${dinero(ventaPorCancelar.total)}? Motivo: ${motivo}.`,
    textoConfirmar: "Sí, cancelar venta",
    irreversible: true,
    onConfirmar: () => enviarCancelacion(motivo),
  });
}

async function enviarCancelacion(motivo) {
  if (cancelacionEnCurso || !ventaPorCancelar) return;   // evita doble clic
  cancelacionEnCurso = true;
  const idVenta = ventaPorCancelar.id_venta;

  let resp, data;
  try {
    resp = await fetch(`${API_VENTAS}/${idVenta}/cancelar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ motivo }),
    });
    data = await leerJson(resp);
  } catch (e) {
    cancelacionEnCurso = false;
    mostrarError("error-ventas", "No se pudo conectar con el servidor. La venta no se canceló.");
    return;
  }
  cancelacionEnCurso = false;
  ventaPorCancelar = null;

  if (!resp.ok) {
    mostrarError("error-ventas", mensajeError(data, "No se pudo cancelar la venta.", resp.status));
    return;
  }

  const merma = data.enviados_a_merma.length;
  avisar(`Venta #${idVenta} cancelada. Insumos devueltos a inventario: ${data.restituidos.length} lote(s)` +
         (merma ? `; enviados a merma por caducidad: ${merma} lote(s).` : "."));
  recargar(fechaFiltro());
}

/* ---------- Devolución de productos específicos (RF 9 + RF 14) ---------- */
async function abrirDevolucion(idVenta) {
  if (!esAdministrador()) return;
  let v;
  try {
    v = await obtenerVenta(idVenta);
  } catch (e) {
    mostrarError("error-ventas", mensajeExcepcion(e, "No se pudo obtener la venta."));
    return;
  }
  ventaPorDevolver = v;
  document.getElementById("devolver-resumen").textContent =
    `Venta #${v.id_venta} por ${dinero(v.total)}${v.total_devuelto > 0 ? ` (ya devuelto ${dinero(v.total_devuelto)})` : ""}. Marca los productos y la cantidad a devolver.`;
  document.getElementById("devolver-renglones").innerHTML = v.detalles.map(d => {
    const restantes = d.cantidad - (d.cantidad_devuelta || 0);
    const yaDevuelto = d.cantidad_devuelta ? ` · ya devueltos: ${d.cantidad_devuelta}` : "";
    return `
      <label class="renglon-devolucion">
        <input type="checkbox" class="chk-devolver" data-detalle="${d.id_detalle}" ${restantes ? "" : "disabled"}>
        <span>${escaparHtml(d.nombre)} <small>(${d.cantidad} × ${dinero(d.precio_unitario)}${yaDevuelto})</small></span>
        <input type="number" class="cant-devolver" data-detalle="${d.id_detalle}" min="1" max="${restantes}" step="1"
               value="${restantes ? 1 : 0}" ${restantes ? "" : "disabled"} aria-label="Cantidad a devolver de ${escaparHtml(d.nombre)}">
      </label>`;
  }).join("");
  document.getElementById("motivo-devolucion").selectedIndex = 0;
  mostrarError("error-devolucion", "");
  abrirModal("modal-devolver");
}

function renglonesElegidos() {
  return [...document.querySelectorAll(".chk-devolver")]
    .filter(chk => chk.checked)
    .map(chk => {
      const cant = document.querySelector(`.cant-devolver[data-detalle="${chk.dataset.detalle}"]`);
      return { id_detalle: parseInt(chk.dataset.detalle, 10), cantidad: parseInt(cant.value, 10) || 0 };
    });
}

function pedirConfirmacionDevolucion() {
  if (!ventaPorDevolver) return;
  const renglones = renglonesElegidos();
  if (!renglones.length) {
    mostrarError("error-devolucion", "Marca al menos un producto para devolver.");
    return;
  }
  const detalles = Object.fromEntries(ventaPorDevolver.detalles.map(d => [d.id_detalle, d]));
  for (const r of renglones) {
    const d = detalles[r.id_detalle];
    const restantes = d.cantidad - (d.cantidad_devuelta || 0);
    if (r.cantidad < 1 || r.cantidad > restantes) {
      mostrarError("error-devolucion", `De «${d.nombre}» puedes devolver de 1 a ${restantes}.`);
      return;
    }
  }
  const motivo = document.getElementById("motivo-devolucion").value;
  const lista = renglones.map(r => `${r.cantidad} × ${detalles[r.id_detalle].nombre}`).join(", ");
  const monto = renglones.reduce((acc, r) => acc + r.cantidad * detalles[r.id_detalle].precio_unitario, 0);
  cerrarModal("modal-devolver");
  mostrarConfirmacion({
    titulo: "Devolver productos",
    mensaje: `¿Confirmas la devolución de ${lista} (${dinero(monto)}) de la venta #${ventaPorDevolver.id_venta}? Motivo: ${motivo}.`,
    textoConfirmar: "Sí, devolver",
    irreversible: true,
    onConfirmar: () => enviarDevolucion(motivo, renglones),
  });
}

async function enviarDevolucion(motivo, renglones) {
  if (devolucionEnCurso || !ventaPorDevolver) return;
  devolucionEnCurso = true;
  const idVenta = ventaPorDevolver.id_venta;
  let resp, data;
  try {
    resp = await fetch(`${API_VENTAS}/${idVenta}/devolver`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ motivo, renglones }),
    });
    data = await leerJson(resp);
  } catch (e) {
    devolucionEnCurso = false;
    mostrarError("error-ventas", "No se pudo conectar con el servidor. No se registró la devolución.");
    return;
  }
  devolucionEnCurso = false;
  ventaPorDevolver = null;
  if (!resp.ok) {
    mostrarError("error-ventas", mensajeError(data, "No se pudo registrar la devolución.", resp.status));
    return;
  }
  const merma = (data.enviados_a_merma || []).length;
  avisar(`Devolución registrada en la venta #${idVenta}: ${dinero(data.monto_devuelto)}. Neto: ${dinero(data.total_neto)}` +
         (merma ? `. ${merma} lote(s) caducado(s) enviados a merma.` : "."));
  recargar(fechaFiltro());
}

/* ---------- Corte de caja ---------- */
let corteActual = null;

async function cargarCorte(fecha) {
  mostrarError("error-corte", "");
  try {
    const resp = await fetch(`${API_VENTAS}/corte?fecha=${fecha}`);
    const c = await leerJson(resp);
    if (!resp.ok) throw new Error(mensajeError(c, "No se pudo calcular el corte de caja.", resp.status));
    corteActual = c;
  } catch (e) {
    mostrarError("error-corte", mensajeExcepcion(e, "No se pudo calcular el corte de caja."));
    return;
  }
  const c = corteActual;
  const [y, m, d] = c.fecha.split("-");
  document.getElementById("corte-fecha").textContent = `· ${d}/${m}/${y}`;
  document.getElementById("corte-ventas").textContent = dinero(c.ventas_efectivo);
  document.getElementById("corte-cancelaciones").textContent = dinero(c.cancelaciones_efectivo);
  document.getElementById("corte-devoluciones").textContent = dinero(c.devoluciones_efectivo);
  document.getElementById("corte-esperado").textContent = dinero(c.efectivo_esperado);
  document.getElementById("corte-tarjeta").textContent = dinero(c.ventas_tarjeta_netas);
  const cerrado = document.getElementById("corte-cerrado");
  const form = document.getElementById("corte-form");
  if (c.cerrado) {
    const dif = c.cerrado.diferencia;
    cerrado.innerHTML = `<span class="badge badge-gris">Corte cerrado</span> por ${escaparHtml(c.cerrado.responsable)} el ${fechaLegible(c.cerrado.fecha_cierre)} · ` +
      `Esperado ${dinero(c.cerrado.efectivo_esperado)} · Contado ${dinero(c.cerrado.efectivo_fisico)} · ` +
      `<strong>Diferencia ${dif < 0 ? "-" : ""}${dinero(Math.abs(dif))}</strong>`;
    cerrado.style.display = "block";
    form.style.display = "none";
  } else {
    cerrado.style.display = "none";
    form.style.display = esAdministrador() ? "flex" : "none";
  }
  // Reabrir: solo el Administrador y solo si el corte está cerrado
  document.getElementById("btn-reabrir-corte").style.display = c.cerrado && esAdministrador() ? "" : "none";
  const reaperturas = document.getElementById("corte-reaperturas");
  const n = Number(c.reaperturas || 0);
  reaperturas.textContent = n ? `Este corte se reabrió ${n === 1 ? "1 vez" : `${n} veces`} (ver Bitácora).` : "";
  reaperturas.style.display = n ? "block" : "none";
}

/* ---------- Reabrir corte (solo Administrador; confirmación Sí/No y bitácora) ---------- */
let reaperturaEnCurso = false;

function pedirConfirmacionReabrir() {
  if (!corteActual || !corteActual.cerrado || !esAdministrador()) return;
  const [y, m, d] = corteActual.fecha.split("-");
  mostrarConfirmacion({
    titulo: "Reabrir corte de caja",
    mensaje: `¿Reabrir el corte del ${d}/${m}/${y}? Caja podrá volver a cobrar ese día y el próximo cierre ` +
             "se recalculará con todas las ventas del día.",
    textoConfirmar: "Sí, reabrir corte",
    nota: "Queda registrado en la bitácora; el cierre anterior se conserva como reabierto.",
    onConfirmar: enviarReapertura,
  });
}

async function enviarReapertura() {
  if (reaperturaEnCurso || !corteActual) return;
  reaperturaEnCurso = true;
  mostrarError("error-corte", "");
  let resp, data;
  try {
    resp = await fetch(`${API_VENTAS}/corte/reabrir`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fecha: corteActual.fecha }),
    });
    data = await leerJson(resp);
  } catch (e) {
    reaperturaEnCurso = false;
    mostrarError("error-corte", "No se pudo conectar con el servidor. El corte sigue cerrado.");
    return;
  }
  reaperturaEnCurso = false;
  if (!resp.ok) {
    mostrarError("error-corte", mensajeError(data, "No se pudo reabrir el corte.", resp.status));
    return;
  }
  avisar("Corte reabierto: Caja ya puede volver a cobrar.");
  cargarCorte(corteActual.fecha);
}

function pedirConfirmacionCorte() {
  if (!corteActual || corteActual.cerrado) return;
  const valor = document.getElementById("corte-fisico").value;
  const fisico = parseFloat(valor);
  if (valor === "" || isNaN(fisico) || fisico < 0) {
    mostrarError("error-corte", "Escribe el efectivo contado en la caja (0 o más).");
    return;
  }
  const dif = fisico - corteActual.efectivo_esperado;
  const [y, m, d] = corteActual.fecha.split("-");
  mostrarConfirmacion({
    titulo: "Cerrar corte de caja",
    mensaje: `¿Cerrar el corte del ${d}/${m}/${y}? Esperado ${dinero(corteActual.efectivo_esperado)}, contado ${dinero(fisico)}, ` +
             `diferencia ${dif < 0 ? "-" : ""}${dinero(Math.abs(dif))}. Después ya no se puede modificar` +
             (corteActual.fecha === hoyISO() ? " ni se podrán registrar más ventas hoy." : "."),
    textoConfirmar: "Sí, cerrar corte",
    irreversible: true,
    onConfirmar: () => enviarCorte(fisico),
  });
}

async function enviarCorte(fisico) {
  if (corteEnCurso || !corteActual) return;
  corteEnCurso = true;
  let resp, data;
  try {
    resp = await fetch(`${API_VENTAS}/corte/cerrar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fecha: corteActual.fecha, efectivo_fisico: fisico }),
    });
    data = await leerJson(resp);
  } catch (e) {
    corteEnCurso = false;
    mostrarError("error-corte", "No se pudo conectar con el servidor. El corte no se cerró.");
    return;
  }
  corteEnCurso = false;
  if (!resp.ok) {
    mostrarError("error-corte", mensajeError(data, "No se pudo cerrar el corte.", resp.status));
    return;
  }
  avisar("Corte de caja cerrado.");
  document.getElementById("corte-fisico").value = "";
  cargarCorte(corteActual.fecha);
}
