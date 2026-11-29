// Doble de prueba de POST /api/ventas/validar-comanda para los arneses de Node.
// Imita la respuesta del backend a partir de un catálogo de prueba (receta + stock_insumos).
// La regla real vive en services/venta_service.py (validar_comanda) y se prueba en Python
// contra el backend; aquí solo sirve para que caja.js reciba respuestas coherentes.
function validarDoble(catalogo, cuerpo) {
  const stock = catalogo.stock_insumos || {};
  const porId = Object.fromEntries(catalogo.productos.map(p => [p.id_producto, p]));
  const caben = (prod, consumo) => {
    if (!prod || !prod.disponible || !(prod.receta || []).length) return 0;
    let maximo = Infinity;
    prod.receta.forEach(r => {
      const resto = (stock[r.id_insumo] || 0) - (consumo[r.id_insumo] || 0);
      maximo = Math.min(maximo, Math.max(Math.floor(resto / r.cantidad + 1e-9), 0));
    });
    return maximo;
  };
  const sumar = (consumo, prod, n) => (prod ? prod.receta : []).forEach(r => {
    consumo[r.id_insumo] = (consumo[r.id_insumo] || 0) + r.cantidad * n;
  });
  const consumo = {}, ajustada = [], cambios = [], total = {};
  for (const d of cuerpo.detalles || []) {
    const prod = porId[d.id_producto];
    const c = Math.min(d.cantidad, caben(prod, consumo));
    if (c > 0) { ajustada.push({ id_producto: d.id_producto, cantidad: c }); sumar(consumo, prod, c); }
    if (c < d.cantidad) cambios.push({ id_producto: d.id_producto, nombre: prod ? prod.nombre : "?", antes: d.cantidad, despues: c });
    sumar(total, prod, d.cantidad);
  }
  const productos = {};
  catalogo.productos.forEach(p => {
    const m = caben(p, total);
    productos[p.id_producto] = { max_adicional: m, disponible: m > 0 };
  });
  return { productos, ajustada, cambios, comanda_valida: cambios.length === 0 };
}
if (typeof module !== "undefined") module.exports = { validarDoble };
