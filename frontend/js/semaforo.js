const API_SEMAFORO = `${API_BASE}/api/inventario/semaforo`;

let productosInventario = [];
let colorActivo = "todos";

// Todo texto que viene del backend (nombres, categorías, código, unidad, etiquetas) se escapa
// antes de insertarlo como HTML: un insumo llamado <img src=x onerror=...> no debe ejecutar nada.
const esc = t => escaparHtml(t === null || t === undefined ? "" : t);
// El color se usa como clase CSS: solo los tres del semáforo
const COLORES_SEMAFORO = ["verde", "amarillo", "rojo"];
const colorSeguro = c => (COLORES_SEMAFORO.includes(c) ? c : "gris");

async function cargarInventario() {
  try {
    const res = await fetch(API_SEMAFORO);
    if (!res.ok) throw new Error("Error al obtener el inventario");
    const data = await res.json();

    productosInventario = data.productos;

    document.getElementById("txt-suficientes").textContent = `${data.resumen.verde} suficientes`;
    document.getElementById("txt-bajas").textContent = `${data.resumen.amarillo} con existencias bajas`;
    document.getElementById("txt-criticas").textContent = `${data.resumen.rojo} con existencias críticas`;

    poblarCategorias();
    aplicarFiltros();
  } catch (err) {
    console.error("Error cargando inventario:", err);
  }
}

function poblarCategorias() {
  const selectCat = document.getElementById("filtro-categoria");
  const categorias = [...new Set(productosInventario.map(p => p.categoria))];

  const elegida = selectCat.value;   // se conserva el filtro al recargar
  selectCat.innerHTML = `<option value="todas">Todas las categorías</option>` +
    categorias.map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join("");
  if (categorias.includes(elegida)) selectCat.value = elegida;

  actualizarSubcategorias();
}

function actualizarSubcategorias() {
  const catSeleccionada = document.getElementById("filtro-categoria").value;
  const selectSub = document.getElementById("filtro-subcategoria");

  const filtradosPorCat = catSeleccionada === "todas"
    ? productosInventario
    : productosInventario.filter(p => p.categoria === catSeleccionada);

  const subcategorias = [...new Set(filtradosPorCat.map(p => p.subcategoria))];

  const elegida = selectSub.value;
  selectSub.innerHTML = `<option value="todas">Todas las subcategorías</option>` +
    subcategorias.map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join("");
  if (subcategorias.includes(elegida)) selectSub.value = elegida;

  aplicarFiltros();
}

function alternarFiltroColor(color, elemento) {
  if (colorActivo === color) {
    colorActivo = "todos";
    elemento.classList.remove("activo");
  } else {
    colorActivo = color;
    document.querySelectorAll(".leyenda-item").forEach(el => el.classList.remove("activo"));
    elemento.classList.add("activo");
  }
  aplicarFiltros();
}

function aplicarFiltros() {
  const cat = document.getElementById("filtro-categoria").value;
  const sub = document.getElementById("filtro-subcategoria").value;
  const texto = document.getElementById("buscador-producto").value.toLowerCase().trim();

  const lista = productosInventario.filter(p => {
    const okCat = cat === "todas" || p.categoria === cat;
    const okSub = sub === "todas" || p.subcategoria === sub;
    const okColor = colorActivo === "todos" || p.semaforo.color === colorActivo;
    const okTexto = String(p.nombre).toLowerCase().includes(texto) || String(p.codigo).toLowerCase().includes(texto);
    return okCat && okSub && okColor && okTexto;
  });

  renderizarTarjetas(lista);
}

function renderizarTarjetas(lista) {
  const grid = document.getElementById("grid-productos");
  document.getElementById("contador-productos").textContent = `${lista.length} ${lista.length === 1 ? "insumo" : "insumos"}`;

  if (lista.length === 0) {
    grid.innerHTML = `<p style="grid-column: 1 / -1; color: #7c6f66;">No se encontraron insumos con esos filtros.</p>`;
    return;
  }

  grid.innerHTML = lista.map(p => `
    <article class="prod-card ${colorSeguro(p.semaforo.color)}">
      <div>
        <div class="prod-top">
          <span class="prod-estado">
            <span class="punto-lg punto-${colorSeguro(p.semaforo.color)}"></span>
            ${esc(p.semaforo.etiqueta)}
          </span>
          <span class="prod-codigo">${esc(p.codigo)}</span>
        </div>
        <h2 class="prod-nombre">${esc(p.nombre)}</h2>
      </div>

      <div class="prod-metricas">
        <div>
          <span class="metrica-label">Existencia actual</span>
          <span class="metrica-actual">${esc(p.existencia_actual)}</span>
          <span class="metrica-unidad">${esc(p.unidad)}</span>
        </div>
        <div>
          <span class="metrica-label">Existencia mínima</span>
          <span class="metrica-minima">${esc(p.existencia_minima)}</span>
          <span class="metrica-unidad">${esc(p.unidad)}</span>
        </div>
      </div>

      <div class="prod-footer">
        <span class="prod-pct">${esc(textoNivel(p.semaforo))}</span>
        <button type="button" class="prod-link" onclick="verDetalleProducto(${Number(p.id)})">Ver detalle →</button>
      </div>
    </article>
  `).join("");
}

// RI 3: "85% del mínimo"; con umbral mínimo 0 no hay porcentaje (el backend manda null): "Sin mínimo"
function textoNivel(semaforo) {
  const pct = semaforo ? semaforo.porcentaje : null;
  if (pct === null || pct === undefined || (semaforo && semaforo.sin_minimo)) return "Sin mínimo";
  return `${pct}% del mínimo`;
}

function verDetalleProducto(id) {
  const prod = productosInventario.find(p => p.id === id);
  if (!prod) return;

  document.getElementById("modal-prod-titulo").textContent = `${prod.nombre} (${prod.codigo})`;
  document.getElementById("modal-prod-contenido").innerHTML = `
    <p><strong>Categoría:</strong> ${esc(prod.categoria)} · ${esc(prod.subcategoria)}</p>
    <p><strong>Existencia actual:</strong> ${esc(prod.existencia_actual)} ${esc(prod.unidad)}</p>
    <p><strong>Existencia mínima:</strong> ${esc(prod.existencia_minima)} ${esc(prod.unidad)}</p>
    <p><strong>Nivel actual:</strong> ${esc(textoNivel(prod.semaforo))} (${esc(prod.semaforo.etiqueta)})</p>
  `;
  abrirModal("modal-detalle-producto");
}

// RF 10: existencias "en tiempo real". La vista se recarga al volver a la pestaña o
// ventana (después de vender en Caja, por ejemplo) y cada 15 s mientras está visible.
const INTERVALO_REFRESCO_MS = 15000;

function recargarSiVisible() {
  if (document.visibilityState === "hidden") return;
  cargarInventario();
}

document.addEventListener("DOMContentLoaded", () => {
  cargarInventario();
  setInterval(recargarSiVisible, INTERVALO_REFRESCO_MS);
});
document.addEventListener("visibilitychange", recargarSiVisible);
window.addEventListener("focus", recargarSiVisible);