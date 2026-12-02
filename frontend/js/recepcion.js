const API_ALMACEN = `${API_BASE}/api/almacen`;
let catalogosInsumos = [];

function mostrarMensajeRecepcion(texto, esError = false) {
  const cont = document.getElementById("alerta-recepcion");
  cont.innerHTML = `<div style="padding:12px 16px; border-radius:8px; margin-bottom:16px; font-weight:500;
    background:${esError ? "#fee2e2" : "#dcfce7"}; color:${esError ? "#b91c1c" : "#166534"};">
    ${escaparHtml(texto)}
  </div>`;
  setTimeout(() => { cont.innerHTML = ""; }, 5000);
}

async function cargarCatalogosRecepcion() {
  try {
    const res = await fetch(`${API_ALMACEN}/catalogos`);
    const data = await res.json();
    catalogosInsumos = data.insumos || [];

    const selInsumo = document.getElementById("rec-insumo");
    selInsumo.innerHTML = catalogosInsumos.map(i =>
      `<option value="${i.id_insumo}">${escaparHtml(i.nombre)} · ${escaparHtml(i.unidad_medida)}</option>`
    ).join("");

    const selProv = document.getElementById("rec-proveedor");
    selProv.innerHTML = `<option value="">-- Sin proveedor --</option>` +
      (data.proveedores || []).map(p => `<option value="${p.id_proveedor}">${escaparHtml(p.nombre)}</option>`).join("");

    preseleccionarInsumoDeUrl();
    actualizarUnidadPorDefecto();
  } catch (err) {
    mostrarMensajeRecepcion("No se pudieron cargar los catálogos desde el backend.", true);
  }
}

// ?insumo=<id_insumo> (botón "Reabastecer" del Panel principal): deja ese insumo elegido
function preseleccionarInsumoDeUrl() {
  const valor = new URLSearchParams(window.location.search).get("insumo");
  if (!valor) return;
  const ins = catalogosInsumos.find(i => String(i.id_insumo) === valor);
  if (!ins) {
    mostrarMensajeRecepcion("El insumo indicado ya no está activo o no existe. Elige uno de la lista.", true);
    return;
  }
  document.getElementById("rec-insumo").value = String(ins.id_insumo);
  document.getElementById("rec-cantidad").focus();
}

function actualizarUnidadPorDefecto() {
  const idSel = parseInt(document.getElementById("rec-insumo").value, 10);
  const ins = catalogosInsumos.find(i => i.id_insumo === idSel);
  if (!ins) return;

  // SOLO las unidades válidas del insumo (las calcula el backend: unidad de compra con su
  // factor, múltiplo de la base y la base). La primera, la unidad de compra, queda elegida.
  const selUnidad = document.getElementById("rec-unidad");
  selUnidad.innerHTML = unidadesDeInsumo(ins).map(u =>
    `<option value="${escaparHtml(u.unidad)}">${escaparHtml(textoUnidad(u, ins.unidad_medida))}</option>`
  ).join("");
  selUnidad.value = unidadesDeInsumo(ins)[0].unidad;

  document.getElementById("rec-caducidad").required = Boolean(ins.es_perecedero);
  actualizarEtiquetaCosto(ins);
}

function unidadesDeInsumo(ins) {
  if (Array.isArray(ins.unidades) && ins.unidades.length) return ins.unidades;
  return [{ unidad: ins.unidad_medida, factor: 1 }];   // catálogo sin la lista: solo la base
}

// "cja (1 cja = 50 pza)", "kg (1 kg = 1000 g)", "ml (unidad base)"
function textoUnidad(u, base) {
  if (Number(u.factor) === 1 && u.unidad.toLowerCase() === String(base).toLowerCase()) return `${u.unidad} (unidad base)`;
  return `${u.unidad} (1 ${u.unidad} = ${Number(u.factor)} ${base})`;
}

// El costo se captura SIEMPRE por unidad de compra del catálogo (ej. $22 por L), como en la
// factura; el backend lo divide entre factor_conversion para el costo por unidad base.
function actualizarEtiquetaCosto(ins) {
  const unidad = ins.unidad_compra || ins.unidad_medida;
  const factor = Number(ins.factor_conversion || 1);
  document.getElementById("rec-costo-unidad").textContent = unidad;
  document.getElementById("rec-costo").placeholder = factor !== 1
    ? `Ej: 22.00 por ${unidad} (1 ${unidad} = ${factor} ${ins.unidad_medida})`
    : `Ej: 22.00 por ${unidad}`;
}

// RF 4.1: "2026-12-02 09:15" (fecha_entrada del API, ya en hora del negocio) -> "02/12/2026 09:15"
function textoFechaRecepcion(valor) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}:\d{2})/.exec(String(valor || ""));
  return m ? `${m[3]}/${m[2]}/${m[1]} ${m[4]}` : (valor ? String(valor) : "—");
}

// RF 4.1 CA1: fecha y hora actuales del negocio, solo para mostrar. No es un campo del formulario
// ni se manda al backend: el sistema asigna la fecha de recepción con su reloj al guardar.
function actualizarFechaRecepcion() {
  const el = document.getElementById("rec-fecha-recepcion");
  if (!el) return;
  el.textContent = new Date().toLocaleString("es-MX", {
    timeZone: zonaNegocio(), day: "2-digit", month: "2-digit", year: "numeric",
    hour: "2-digit", minute: "2-digit", hour12: false,
  });
}

async function cargarTablaLotes() {
  const tbody = document.getElementById("tabla-lotes-body");
  try {
    const res = await fetch(`${API_ALMACEN}/lotes`);
    const data = await res.json();
    const lotes = data.lotes || [];

    if (!lotes.length) {
      tbody.innerHTML = `<tr><td colspan="8" style="padding:12px;">No hay lotes registrados.</td></tr>`;
      return;
    }

    tbody.innerHTML = lotes.map(l => `
      <tr style="border-bottom:1px solid #eee;">
        <td style="padding:10px; font-weight:600;">${escaparHtml(l.codigo_lote)}</td>
        <td style="padding:10px;">${escaparHtml(l.insumo)}</td>
        <td style="padding:10px;">${escaparHtml(l.proveedor)}</td>
        <td style="padding:10px;">${l.cantidad_recibida} ${escaparHtml(l.unidad)}</td>
        <td style="padding:10px; font-weight:600;">${l.cantidad_disponible} ${escaparHtml(l.unidad)}</td>
        <td style="padding:10px;">${escaparHtml(l.caducidad || "No perecedero")}</td>
        <td style="padding:10px;">${escaparHtml(l.numero_factura)}</td>
        <td style="padding:10px;">${escaparHtml(textoFechaRecepcion(l.fecha_entrada))}</td>
      </tr>
    `).join("");
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="8" style="padding:12px; color:#b91c1c;">Error al conectar con el servidor.</td></tr>`;
  }
}

// RF 4: código de lote del proveedor (mismas reglas que el backend; el backend manda)
const PATRON_LOTE = /^[A-Z0-9-]{3,30}$/;

function normalizarLote(texto) {
  return String(texto || "").trim().toUpperCase();
}

// Nota de recepción (opcional): texto libre corto; vacía -> null (mismas reglas que el backend)
const LARGO_MAX_NOTA = 30;
function normalizarNota(texto) {
  return String(texto || "").trim().split(/\s+/).filter(Boolean).join(" ");
}

document.addEventListener("DOMContentLoaded", () => {
  actualizarFechaRecepcion();
  setInterval(actualizarFechaRecepcion, 30 * 1000);   // se mantiene al minuto
  cargarCatalogosRecepcion();
  cargarTablaLotes();

  document.getElementById("rec-insumo").addEventListener("change", actualizarUnidadPorDefecto);

  document.getElementById("form-recepcion").addEventListener("submit", async (e) => {
    e.preventDefault();
    const provVal = document.getElementById("rec-proveedor").value;
    const cadVal = document.getElementById("rec-caducidad").value;

    const codigoLote = normalizarLote(document.getElementById("rec-lote").value);
    if (!PATRON_LOTE.test(codigoLote)) {
      mostrarMensajeRecepcion("El lote debe tener de 3 a 30 caracteres y usar solo letras, números y guiones (ej. LA-011126).", true);
      return;
    }

    const nota = normalizarNota(document.getElementById("rec-factura").value);
    if (nota.length > LARGO_MAX_NOTA) {
      mostrarMensajeRecepcion(`La nota de recepción admite como máximo ${LARGO_MAX_NOTA} caracteres.`, true);
      return;
    }

    const payload = {
      id_insumo: parseInt(document.getElementById("rec-insumo").value, 10),
      id_proveedor: provVal ? parseInt(provVal, 10) : null,
      cantidad_ingresada: parseFloat(document.getElementById("rec-cantidad").value),
      unidad_compra: document.getElementById("rec-unidad").value,
      costo_unitario: parseFloat(document.getElementById("rec-costo").value),
      caducidad: cadVal || null,
      codigo_lote: codigoLote,
      numero_factura: nota || null
    };

    try {
      const res = await fetch(`${API_ALMACEN}/recepcion`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await leerJsonSeguro(res);

      if (!res.ok) {
        mostrarMensajeRecepcion(mensajeError(data, "Error al registrar la entrada.", res.status), true);
        return;
      }

      mostrarMensajeRecepcion(`${data.mensaje}: +${data.cantidad_guardada} ${data.unidad_base} de ${data.insumo} (lote ${data.codigo_lote})`);
      document.getElementById("form-recepcion").reset();
      actualizarUnidadPorDefecto();
      actualizarFechaRecepcion();
      cargarTablaLotes();
    } catch (err) {
      mostrarMensajeRecepcion(mensajeExcepcion(err, "Error de red al guardar el lote."), true);
    }
  });
});