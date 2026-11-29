// =========================================================
// Módulo 03_Caja + Modales M3_Cobro y M1_Confirmacion
// Autor: Francisco
// =========================================================

const API_URL = `${API_BASE}/api/ventas`;

// Sin catálogo simulado: si el backend no responde, Caja lo dice y no permite cobrar
// (mostrar precios inventados ocultaría el error real).
const MENSAJE_SIN_MENU = "No se pudo cargar el menú; verifica que el sistema esté encendido.";

let productos = [];
let disponibilidad = {};  // { id_producto: unidades MÁS que caben } según POST /validar-comanda (backend)
let menuCargado = false;  // false = el backend no respondió: no se puede cobrar
let corteCerrado = false; // true = el corte de hoy ya se cerró: no se cobra hasta mañana
let avisoCorte = "";
let categorias = [];       // pestañas: categorías de los productos activos (las manda el backend)
let categoriaActual = null;
let comanda = []; // [{ id_producto, nombre, precio, cantidad }]

document.addEventListener("DOMContentLoaded", () => {
  cargarProductos();
  configurarEventos();
  // Con el corte cerrado, Caja vuelve a preguntar cada 30 s y al regresar a la pestaña:
  // si el Administrador lo reabre, el cobro se habilita sin recargar la página.
  if (typeof setInterval === "function") setInterval(revisarReapertura, 30000);
  document.addEventListener("visibilitychange", revisarReapertura);
});

function revisarReapertura() {
  if (!corteCerrado || document.visibilityState === "hidden") return;
  cargarProductos();
}

// 1. Cargar productos desde FastAPI. Si no responde: aviso y cobro deshabilitado.
async function cargarProductos() {
  try {
    const resp = await fetch(`${API_URL}/productos-disponibles`);
    if (!resp.ok) throw new Error("Backend no disponible");
    const data = await resp.json();
    productos = data.productos || [];
    categorias = categoriasDe(data);
    corteCerrado = Boolean(data.corte_cerrado);
    avisoCorte = data.aviso_corte || (corteCerrado ? "El corte de hoy ya se cerró." : "");
    // Con la comanda vacía, lo que cabe es max_porciones; si ya hay comanda, lo calcula el backend
    disponibilidad = Object.fromEntries(productos.map(p => [p.id_producto, p.disponible ? (p.max_porciones || 0) : 0]));
    menuCargado = true;
  } catch (e) {
    productos = [];
    categorias = [];
    disponibilidad = {};
    menuCargado = false;
  }
  actualizarEstadoMenu();
  renderizarCategorias();
  if (menuCargado && comanda.length) await validarComanda();
  renderizarProductos();
  renderizarComanda();
}

function actualizarEstadoMenu() {
  const btnCobrar = document.getElementById("btn-abrir-cobro");
  if (btnCobrar) {
    btnCobrar.disabled = !menuCargado || corteCerrado;
    btnCobrar.title = !menuCargado ? MENSAJE_SIN_MENU : (corteCerrado ? avisoCorte : "");
  }
  const aviso = document.getElementById("aviso-corte");
  if (aviso) {
    aviso.textContent = menuCargado && corteCerrado ? avisoCorte : "";
    aviso.style.display = menuCargado && corteCerrado ? "block" : "none";
  }
  const alerta = document.getElementById("alerta-stock");
  if (!menuCargado) {
    alerta.textContent = MENSAJE_SIN_MENU;
    alerta.style.display = "block";
  } else if (alerta.textContent === MENSAJE_SIN_MENU) {
    alerta.style.display = "none";
  }
}

// ---------------------------------------------------------------
// Disponibilidad en pantalla (RF 7.1). La calcula el backend con la comanda
// completa (POST /api/ventas/validar-comanda): los productos comparten insumos,
// así que si la leche alcanza para 10 y ya hay 6 lattes, solo caben 4 capuchinos.
// Aquí solo se pinta; el cobro vuelve a validar todo dentro de la transacción (RF 7).
// ---------------------------------------------------------------
function buscarProducto(idProducto) {
  return productos.find(p => p.id_producto === idProducto) || null;
}

function detallesComanda() {
  return comanda.map(item => ({ id_producto: item.id_producto, cantidad: item.cantidad }));
}

let turnoValidacion = 0;
async function validarComanda() {
  const turno = ++turnoValidacion;
  try {
    const resp = await fetch(`${API_URL}/validar-comanda`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ detalles: detallesComanda() }),
    });
    if (!resp.ok) return null;
    const data = await resp.json();
    if (turno === turnoValidacion) {
      disponibilidad = Object.fromEntries(Object.entries(data.productos || {}).map(([id, d]) => [Number(id), d.max_adicional]));
    }
    return data;
  } catch (e) {
    return null;   // sin respuesta se conserva lo último conocido; el cobro valida de nuevo
  }
}

// Unidades MÁS de este producto que caben (dato del backend)
function maximoAdicional(prod) {
  if (!prod || !prod.disponible) return 0;
  const valor = disponibilidad[prod.id_producto];
  return typeof valor === "number" ? valor : 0;
}

// Las acciones sobre la comanda se encadenan: cada una espera la validación de la anterior
let colaComanda = Promise.resolve();
function enCola(accion) {
  colaComanda = colaComanda.then(accion).catch(() => {});
  return colaComanda;
}

// Avisos no bloqueantes (toast de menu.js): no hay que cerrarlos, así no suman toques (RF 16)
function avisar(texto, tipo = "ok") {
  if (typeof mostrarToast === "function") mostrarToast(texto, tipo);
}

function cantidadEnComanda(idProducto) {
  const item = comanda.find(i => i.id_producto === idProducto);
  return item ? item.cantidad : 0;
}

function mostrarAvisoStock(prod) {
  const total = cantidadEnComanda(prod.id_producto);
  const alerta = document.getElementById("alerta-stock");
  alerta.textContent = total > 0
    ? `Solo hay insumos para ${total} ${prod.nombre} con lo que ya llevas en la comanda.`
    : `No hay insumos para ningún ${prod.nombre} con lo que ya llevas en la comanda.`;
  alerta.style.display = "block";
}

// Categorías de las pestañas: las del backend o, si no vienen, las de los productos recibidos
function categoriasDe(data) {
  if (Array.isArray(data.categorias) && data.categorias.length) return data.categorias;
  return [...new Set((data.productos || []).map(p => p.categoria).filter(Boolean))];
}

// Pestañas generadas a partir de las categorías (sin lista fija en el HTML). Se conserva la
// pestaña elegida si sigue existiendo; si no, queda la primera.
function renderizarCategorias() {
  const barra = document.getElementById("categorias-bar");
  if (!barra) return;
  if (!categorias.includes(categoriaActual)) categoriaActual = categorias[0] || null;
  barra.innerHTML = categorias.map(cat =>
    `<button type="button" class="btn-categoria" aria-pressed="${cat === categoriaActual}" data-cat="${escaparTexto(cat)}">${escaparTexto(cat)}</button>`
  ).join("");
}

// 2. Dibujar botones táctiles de productos según categoría activa
function renderizarProductos() {
  const grid = document.getElementById("productos-grid");
  grid.innerHTML = "";

  if (!menuCargado) {
    grid.innerHTML = `<p style="color:#b91c1c;">${MENSAJE_SIN_MENU}</p>`;
    return;
  }

  const filtrados = productos.filter(p => p.categoria === categoriaActual);

  if (filtrados.length === 0) {
    grid.innerHTML = `<p style="color:#8D6E63;">No hay productos en esta categoría.</p>`;
    return;
  }

  filtrados.forEach(prod => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn-producto";
    const caben = maximoAdicional(prod);
    const agotado = caben <= 0;
    btn.disabled = agotado;

    const textoPrecio = agotado
      ? `$${prod.precio.toFixed(2)} · ${prod.disponible ? "Agotado" : "Sin stock"}`
      : `$${prod.precio.toFixed(2)}`;
    const textoQuedan = Number.isFinite(caben)
      ? `<span class="prod-quedan">${agotado ? "Quedan 0" : `Quedan ${caben}`}</span>`
      : "";

    btn.innerHTML = `
      <span class="prod-nombre">${escaparTexto(prod.nombre)}</span>
      <span class="prod-precio">${textoPrecio}</span>
      ${textoQuedan}
    `;

    if (!agotado) {
      btn.addEventListener("click", () => agregarAComanda(prod));
    }

    grid.appendChild(btn);
  });
}

// 3. Agregar producto o sumar cantidad en la comanda
function escaparTexto(t) {
  return typeof escaparHtml === "function" ? escaparHtml(t) : String(t);
}

function agregarAComanda(producto) {
  return enCola(async () => {
    ocultarAlertaStock();
    if (maximoAdicional(producto) < 1) {
      mostrarAvisoStock(producto);
      renderizarProductos();
      return;
    }
    const existente = comanda.find(item => item.id_producto === producto.id_producto);
    if (existente) {
      existente.cantidad += 1;
    } else {
      comanda.push({ id_producto: producto.id_producto, nombre: producto.nombre, precio: producto.precio, cantidad: 1 });
    }
    await validarComanda();
    renderizarComanda();
  });
}

function cambiarCantidad(idProducto, delta) {
  return enCola(async () => {
    ocultarAlertaStock();
    const idx = comanda.findIndex(item => item.id_producto === idProducto);
    if (idx === -1) return;

    if (delta > 0) {
      const prod = buscarProducto(idProducto);
      if (prod && maximoAdicional(prod) < delta) {
        mostrarAvisoStock(prod);
        renderizarComanda();
        return;
      }
    }

    comanda[idx].cantidad += delta;
    if (comanda[idx].cantidad <= 0) {
      comanda.splice(idx, 1);
    }
    await validarComanda();
    renderizarComanda();
  });
}

// 4. Actualizar tabla de comanda y total en tiempo real
function renderizarComanda() {
  const tbody = document.getElementById("comanda-tbody");
  const totalEl = document.getElementById("comanda-total");

  if (comanda.length === 0) {
    tbody.innerHTML = `
      <tr>
        <td colspan="3" style="text-align:center; color:#8D6E63; padding:20px;">
          Sin productos agregados
        </td>
      </tr>`;
    totalEl.textContent = "Total: $0.00";
    renderizarProductos();
    return;
  }

  tbody.innerHTML = "";
  let total = 0;

  comanda.forEach(item => {
    const subtotal = item.precio * item.cantidad;
    total += subtotal;

    const sinMas = maximoAdicional(buscarProducto(item.id_producto)) < 1;
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><strong>${escaparTexto(item.nombre)}</strong></td>
      <td>
        <div class="ctrl-cant">
          <button type="button" class="btn-cant" onclick="cambiarCantidad(${item.id_producto}, -1)">-</button>
          <span>${item.cantidad}</span>
          <button type="button" class="btn-cant" onclick="cambiarCantidad(${item.id_producto}, 1)"${sinMas ? ' disabled title="No hay insumos para más"' : ""}>+</button>
        </div>
      </td>
      <td>$${subtotal.toFixed(2)}</td>
    `;
    tbody.appendChild(tr);
  });

  totalEl.textContent = `Total: $${total.toFixed(2)}`;
  renderizarProductos();   // actualiza "Quedan N" y los agotados según la comanda
}

function calcularTotal() {
  return comanda.reduce((acc, item) => acc + item.precio * item.cantidad, 0);
}

function ocultarAlertaStock() {
  document.getElementById("alerta-stock").style.display = "none";
  const btn = document.getElementById("btn-ajustar-comanda");
  if (btn) btn.style.display = "none";
}

// RF 7: tras un rechazo por stock, el backend devuelve la comanda reducida a lo que
// alcanza con el inventario actual (en orden de captura); aquí solo se aplica.
function ajustarComanda() {
  return enCola(async () => {
    const data = await validarComanda();
    if (!data) {
      avisar("No se pudo consultar el inventario; intenta de nuevo.", "error");
      return;
    }
    const porId = Object.fromEntries(comanda.map(item => [item.id_producto, item]));
    comanda = (data.ajustada || []).map(r => ({ ...porId[r.id_producto], cantidad: r.cantidad }));
    await validarComanda();
    ocultarAlertaStock();
    renderizarComanda();
    const cambios = (data.cambios || []).map(c => c.despues > 0 ? `${c.nombre}: ${c.antes} → ${c.despues}` : `${c.nombre}: se quitó`);
    avisar(cambios.length ? `Comanda ajustada a lo disponible (${cambios.join(", ")}).` : "La comanda ya cabe en el inventario actual.",
           cambios.length ? "aviso" : "ok");
  });
}

// 5. Configurar eventos de categorías, cancelar (M1) y cobro (M3)
function configurarEventos() {
  // Pestañas de categorías (se generan después: un solo oyente en la barra)
  const barra = document.getElementById("categorias-bar");
  if (barra) {
    barra.addEventListener("click", e => {
      const btn = e.target.closest ? e.target.closest(".btn-categoria") : null;
      if (!btn) return;
      categoriaActual = btn.dataset.cat;
      renderizarCategorias();
      renderizarProductos();
    });
  }

  // Botón Cancelar Comanda -> invoca Modal M1_Confirmacion de menu.js
  document.getElementById("btn-cancelar-comanda").addEventListener("click", () => {
    if (comanda.length === 0) return;

    if (typeof mostrarConfirmacion === "function") {
      mostrarConfirmacion({
        titulo: "Cancelar comanda",
        mensaje: "¿Está seguro de que desea cancelar la comanda actual?",
        onConfirmar: () => {
          comanda = [];
          ocultarAlertaStock();
          renderizarComanda();
        }
      });
    }
  });

  // Botón Cobrar -> abre Modal M3_Cobro
  document.getElementById("btn-abrir-cobro").addEventListener("click", abrirCobro);
  document.getElementById("btn-ajustar-comanda").addEventListener("click", ajustarComanda);
  document.getElementById("btn-corte-caja").addEventListener("click", abrirCorteCaja);
  document.getElementById("btn-confirmar-corte").addEventListener("click", pedirConfirmacionCorteCaja);
  document.getElementById("corte-fisico-caja").addEventListener("input", mostrarDiferenciaCorte);

  // RF 16: botones que cobran en un solo toque
  document.getElementById("btn-pago-exacto").addEventListener("click", () =>
    procesarVenta({ formaPago: "Efectivo", monto: calcularTotal() }));
  document.getElementById("btn-pago-tarjeta").addEventListener("click", () =>
    procesarVenta({ formaPago: "Tarjeta externa" }));
  document.querySelectorAll(".btn-billete").forEach(btn => {
    btn.addEventListener("click", () =>
      procesarVenta({ formaPago: "Efectivo", monto: parseFloat(btn.dataset.billete) }));
  });

  // Enter en el monto recibido confirma el cobro
  document.getElementById("input-recibido").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      procesarVenta();
    }
  });

  // Cambio de forma de pago (Efectivo vs Tarjeta externa)
  document.querySelectorAll('input[name="forma_pago"]').forEach(radio => {
    radio.addEventListener("change", (e) => {
      const esEfectivo = e.target.value === "Efectivo";
      document.getElementById("bloque-efectivo").style.display = esEfectivo ? "block" : "none";
      document.getElementById("nota-tarjeta").style.display = esEfectivo ? "none" : "block";
      document.getElementById("error-cobro").style.display = "none";
    });
  });

  // Cálculo automático de cambio en Efectivo
  document.getElementById("input-recibido").addEventListener("input", () => {
    const total = calcularTotal();
    const recibido = parseFloat(document.getElementById("input-recibido").value) || 0;
    const cambio = recibido - total;
    const textoCambio = document.getElementById("texto-cambio");

    if (cambio >= 0) {
      textoCambio.style.color = "#2E7D32";
      textoCambio.textContent = `Cambio: $${cambio.toFixed(2)}`;
    } else {
      textoCambio.style.color = "#C62828";
      textoCambio.textContent = `Faltan: $${Math.abs(cambio).toFixed(2)}`;
    }
  });

  // Confirmar Pago (POST a FastAPI con transacción ACID y PEPS)
  document.getElementById("btn-confirmar-pago").addEventListener("click", procesarVenta);
}

// 5b. Abrir el modal de cobro (M3)
function abrirCobro() {
  if (corteCerrado) {
    avisar(avisoCorte, "error");
    return;
  }
  if (comanda.length === 0) {
    avisar("Agrega al menos un producto a la comanda antes de cobrar.", "aviso");
    return;
  }

  const total = calcularTotal();
  document.getElementById("modal-total-texto").textContent = `Total a cobrar: $${total.toFixed(2)}`;
  document.getElementById("input-recibido").value = total.toFixed(2);
  document.getElementById("texto-cambio").textContent = "Cambio: $0.00";
  document.getElementById("error-cobro").style.display = "none";

  // Efectivo marcado por defecto en la captura manual
  document.querySelector('input[name="forma_pago"][value="Efectivo"]').checked = true;
  document.getElementById("bloque-efectivo").style.display = "block";
  document.getElementById("nota-tarjeta").style.display = "none";

  // Billetes rápidos: solo los que alcanzan para el total
  document.querySelectorAll(".btn-billete").forEach(btn => {
    const alcanza = parseFloat(btn.dataset.billete) >= total;
    btn.disabled = !alcanza;
    btn.title = alcanza ? `Cobrar en efectivo con $${btn.dataset.billete} (cambio $${(parseFloat(btn.dataset.billete) - total).toFixed(2)})` : "No alcanza para el total";
  });

  abrirModal("modal-cobro");
}

// 6. Enviar venta al servidor FastAPI
let cobroEnCurso = false;   // evita cobrar dos veces (doble toque en cualquier botón de cobro)

function botonesCobro() {
  return ["btn-confirmar-pago", "btn-pago-exacto", "btn-pago-tarjeta"]
    .map(id => document.getElementById(id))
    .concat([...document.querySelectorAll(".btn-billete")]);
}

function bloquearCobro(bloquear) {
  const total = calcularTotal();
  botonesCobro().forEach(btn => {
    if (!btn) return;
    const billete = btn.dataset && btn.dataset.billete ? parseFloat(btn.dataset.billete) : null;
    btn.disabled = bloquear || (billete !== null && billete < total);
  });
}

// opciones = { formaPago, monto } desde los botones rápidos; sin opciones usa la captura manual
async function procesarVenta(opciones = {}) {
  if (cobroEnCurso) return;
  if (!menuCargado) {
    const errorSinMenu = document.getElementById("error-cobro");
    errorSinMenu.textContent = MENSAJE_SIN_MENU;
    errorSinMenu.style.display = "block";
    return;
  }

  const total = calcularTotal();
  const formaPago = opciones.formaPago || document.querySelector('input[name="forma_pago"]:checked').value;
  const errorEl = document.getElementById("error-cobro");
  let montoRecibido = total;

  if (formaPago === "Efectivo") {
    montoRecibido = opciones.monto !== undefined
      ? opciones.monto
      : (parseFloat(document.getElementById("input-recibido").value) || 0);
    if (montoRecibido < total) {
      errorEl.textContent = "El monto recibido es menor al total a cobrar.";
      errorEl.style.display = "block";
      return;
    }
  }

  const payload = {
    id_usuario: idUsuarioActual(),   // informativo: el backend toma al cajero de la sesión
    forma_pago: formaPago,
    monto_recibido: montoRecibido,
    detalles: comanda.map(item => ({
      id_producto: item.id_producto,
      cantidad: item.cantidad
    }))
  };

  cobroEnCurso = true;
  bloquearCobro(true);

  // --- Paso 1: llamar al servidor. Sin conexión no se registra nada ni se simula ---
  let resp;
  try {
    resp = await fetch(`${API_URL}/cobrar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
  } catch (err) {
    cobroEnCurso = false;
    bloquearCobro(false);
    // La comanda se conserva: el cajero puede reintentar cuando el sistema responda
    errorEl.textContent = "No se pudo conectar con el sistema; la venta no se registró. La comanda se conserva.";
    errorEl.style.display = "block";
    return;
  }

  // --- Paso 2: leer la respuesta (puede venir sin JSON si el servidor falló) ---
  let data = {};
  try {
    data = await resp.json();
  } catch (e) {
    data = {};
  }
  cobroEnCurso = false;
  bloquearCobro(false);

  // --- Paso 3: el servidor rechazó la venta (falta de insumos, datos inválidos, error) ---
  if (!resp.ok && data.corte_cerrado) {
    // Otro dispositivo cerró el corte de hoy: se bloquea el cobro y la comanda se conserva
    cerrarModal("modal-cobro");
    avisar(mensajeError(data, "El corte de hoy ya se cerró.", resp.status), "error");
    await cargarProductos();
    return;
  }
  if (!resp.ok) {
    // RF 7: el cobro se detiene, no se descuenta nada y la comanda se conserva intacta
    cerrarModal("modal-cobro");
    const alertaStock = document.getElementById("alerta-stock");
    // 409 sin stock, 400 datos inválidos, 422 de validación o 500: siempre texto legible
    let texto = mensajeError(data, "No se realizó el cobro. Revise la comanda e intente de nuevo.", resp.status);
    if (resp.status === 409 && Array.isArray(data.faltantes) && data.faltantes.length) {
      texto += " Falta: " + data.faltantes.map(f =>
        `${f.insumo} (hay ${f.disponible} ${f.unidad || ""}, se necesitan ${f.necesario})`.replace(/\s+\)/, ")")).join("; ") + ".";
    }
    alertaStock.textContent = texto;
    alertaStock.style.display = "block";
    document.getElementById("btn-ajustar-comanda").style.display = resp.status === 409 ? "block" : "none";
    await cargarProductos();   // vuelve a pedir el catálogo: los productos sin stock se ponen en gris
    alertaStock.style.display = "block";
    return;
  }

  // --- Paso 4: venta exitosa (aviso que desaparece solo: no requiere otro toque) ---
  cerrarModal("modal-cobro");
  const cambio = typeof data.cambio === "number" ? data.cambio : (formaPago === "Efectivo" ? (montoRecibido - total) : 0);
  avisar(formaPago === "Efectivo"
    ? `Venta #${data.id_venta} registrada · Cambio: $${cambio.toFixed(2)}`
    : `Venta #${data.id_venta} registrada · Pago con tarjeta`, "ok");
  comanda = [];
  renderizarComanda();
  cargarProductos();
}

// =========================================================
// 7. Corte de caja del día (lo cierra el Barista/Cajero; el backend calcula todo)
// =========================================================
let corteCaja = null;
let corteCajaEnCurso = false;

function pesos(n) {
  return `$${Number(n).toFixed(2)}`;
}

async function abrirCorteCaja() {
  const errorEl = document.getElementById("error-corte-caja");
  errorEl.style.display = "none";
  try {
    const resp = await fetch(`${API_URL}/corte`);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(mensajeError(data, "No se pudo consultar el corte de caja.", resp.status));
    corteCaja = data;
  } catch (e) {
    avisar(mensajeExcepcion(e, "No se pudo consultar el corte de caja."), "error");
    return;
  }
  const c = corteCaja;
  document.getElementById("corte-esperado-texto").textContent = `Efectivo esperado: ${pesos(c.efectivo_esperado)}`;
  document.getElementById("corte-desglose").textContent =
    `Ventas en efectivo ${pesos(c.ventas_efectivo)} − cancelaciones ${pesos(c.cancelaciones_efectivo)} − ` +
    `devoluciones ${pesos(c.devoluciones_efectivo)}. Con tarjeta: ${pesos(c.ventas_tarjeta_netas)}.`;
  const cerrado = document.getElementById("corte-estado-cerrado");
  const captura = document.getElementById("corte-captura");
  const btn = document.getElementById("btn-confirmar-corte");
  if (c.cerrado) {
    cerrado.textContent = `El corte de hoy ya lo cerró ${c.cerrado.responsable}: contado ${pesos(c.cerrado.efectivo_fisico)}, ` +
      `diferencia ${c.cerrado.diferencia < 0 ? "-" : ""}${pesos(Math.abs(c.cerrado.diferencia))}.`;
    cerrado.style.display = "block";
    captura.style.display = "none";
    btn.style.display = "none";
  } else {
    cerrado.style.display = "none";
    captura.style.display = "block";
    btn.style.display = "";
    document.getElementById("corte-fisico-caja").value = "";
    document.getElementById("corte-diferencia-texto").textContent = "";
  }
  abrirModal("modal-corte");
}

function mostrarDiferenciaCorte() {
  if (!corteCaja) return;
  const valor = parseFloat(document.getElementById("corte-fisico-caja").value);
  const el = document.getElementById("corte-diferencia-texto");
  if (isNaN(valor)) { el.textContent = ""; return; }
  const dif = valor - corteCaja.efectivo_esperado;
  el.textContent = `Diferencia: ${dif < 0 ? "-" : ""}${pesos(Math.abs(dif))}`;
}

function pedirConfirmacionCorteCaja() {
  if (!corteCaja || corteCaja.cerrado) return;
  const valor = document.getElementById("corte-fisico-caja").value;
  const fisico = parseFloat(valor);
  const errorEl = document.getElementById("error-corte-caja");
  if (valor === "" || isNaN(fisico) || fisico < 0) {
    errorEl.textContent = "Escribe el efectivo contado en la caja (0 o más).";
    errorEl.style.display = "block";
    return;
  }
  const dif = fisico - corteCaja.efectivo_esperado;
  cerrarModal("modal-corte");
  mostrarConfirmacion({
    titulo: "Cerrar corte de caja",
    mensaje: `¿Cerrar el corte de hoy? Esperado ${pesos(corteCaja.efectivo_esperado)}, contado ${pesos(fisico)}, ` +
             `diferencia ${dif < 0 ? "-" : ""}${pesos(Math.abs(dif))}. Después ya no se podrán registrar más ventas hoy.`,
    textoConfirmar: "Sí, cerrar corte",
    irreversible: true,
    onConfirmar: () => enviarCorteCaja(fisico),
  });
}

async function enviarCorteCaja(fisico) {
  if (corteCajaEnCurso || !corteCaja) return;
  corteCajaEnCurso = true;
  let resp, data;
  try {
    resp = await fetch(`${API_URL}/corte/cerrar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fecha: corteCaja.fecha, efectivo_fisico: fisico }),
    });
    data = await resp.json().catch(() => ({}));
  } catch (e) {
    corteCajaEnCurso = false;
    avisar("No se pudo conectar con el sistema; el corte no se cerró.", "error");
    return;
  }
  corteCajaEnCurso = false;
  if (!resp.ok) {
    avisar(mensajeError(data, "No se pudo cerrar el corte.", resp.status), "error");
    return;
  }
  const d = data.cerrado;
  avisar(`Corte cerrado · Esperado ${pesos(d.efectivo_esperado)} · Contado ${pesos(d.efectivo_fisico)} · ` +
         `Diferencia ${d.diferencia < 0 ? "-" : ""}${pesos(Math.abs(d.diferencia))}`, "ok");
  await cargarProductos();   // con el corte cerrado, el cobro de hoy queda bloqueado
}
