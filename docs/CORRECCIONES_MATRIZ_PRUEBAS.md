# Correcciones a partir de la Matriz de Pruebas del equipo evaluador

**Proyecto:** La Esquina del Café: Sistema de Control de Inventarios para Cafeterías
**Materia:** Ingeniería de Software, 6CM15, ESIME Culhuacán, IPN · **Equipo 2**
**Documentos base:** SRS v1.1 (congelado) y Documento de Diseño v2.1. Ante un conflicto prevalece el SRS.
**Rama:** `fix/matriz-pruebas` · **Fecha:** noviembre de 2026

Agradecemos al equipo evaluador la ejecución de la matriz de 45 casos de prueba. Este documento
responde a cada caso que no pasó y a las recomendaciones recibidas: el diagnóstico, la
corrección (o la justificación, cuando el comportamiento observado es el que pide el SRS), el
commit que la contiene y la prueba automática que la demuestra.

Todas las pruebas están en `backend/pruebas/` y se ejecutan con
`python3 backend/pruebas/correr_todas.py`. Resultado al cerrar las correcciones:
**21 de 21 pruebas en OK** (751 comprobaciones), con SQLite. Además se verificaron con
**MySQL 8** la concurrencia del cobro, los triggers de la bitácora y la migración de una base con
el esquema anterior.

---

## 1. Resumen por caso

| Id del caso | Estado original | Diagnóstico | Corrección / Justificación | Commit | Prueba que lo demuestra |
|---|---|---|---|---|---|
| **CP-FUN-08** | Falló | Defecto real. Tres causas: (a) insumos duplicados en los datos iniciales ("Leche entera" y "Leche entera 1 L"): la receta descontaba de uno y el tester veía el otro; (b) Semáforo, Panel y Caducidades calculaban la existencia vigente distinto que Caja (contaban lotes marcados Caducado con fecha futura); (c) el semáforo no se refrescaba después de vender. También el "código" del semáforo era la factura del primer lote. | Datos iniciales con un insumo por concepto; una sola función de existencia vigente (`existencias_vigentes()`) para Inventario, Caja, Panel y Caducidades; el semáforo se recarga al volver a la pestaña y cada 15 s; código de insumo `INS-001`. Después de cualquier movimiento las cuatro vistas muestran la misma cifra. | `7e6a9a2`, `d557cbb` | `prueba_inventario_vigente.py` (3 Panqués: harina −150 g, mantequilla −60 g, azúcar −75 g, huevo −1.5 pza; recepción, merma, cancelación y devolución) |
| **CP-FUN-04** | Falló | Defecto real: no existía el campo Lote; el No. de factura se usaba como identificador del lote. | Columna `codigo_lote` obligatoria y única por insumo (modelo, `estructura.sql` y migración); campo **Lote \*** en Recepción con validación en frontend y backend; se muestra en Recepción, Caducidades, Mermas, detalle de venta (consumo PEPS por lote), Panel y reportes. El campo de factura se conserva en `numero_factura` (el Diseño v2.1 lo define para `lote_insumo`), pero como RF 4 no lo pide ahora es la **Nota de recepción (opcional)**: texto libre corto, sin formato `FAC-` y sin repetirse para el mismo insumo si se captura (ver sección 5, bug 3). Bajo el campo Lote hay una ayuda que explica qué es el lote. | `c21d712` | `prueba_lote.py`, `prueba_migraciones.py` |
| **CP-NFUN-01** | Falló | Defecto real: la política exigía longitud, una letra y un número, pero no rechazaba símbolos. El SRS dice "alfanumérica". | Regla `[A-Za-z0-9]{8,}` con al menos una letra y un número, en alta, edición y recuperación; se rechazan símbolos, espacios, ñ y acentos. El frontend la replica solo como ayuda. Las contraseñas ya guardadas no se invalidan. | `81dce28` | `prueba_contrasenas.py` (rechaza `Ar3c7%dY`, `Cafe 2026`, `Café2026`, `Cafe123`, `12345678`, `abcdefgh`; acepta `Cafe2026`) |
| **CP-NFUN-07** | Falló | Defecto real: con tarjeta o con cambio la venta tomaba 4 interacciones por el radio de forma de pago y el `alert()` de éxito. | Botones de un toque en el cobro: **Pago exacto**, **Tarjeta** y billetes **$50/$100/$200/$500** (solo los que alcanzan). Avisos no bloqueantes que desaparecen solos. Cualquier venta de un producto = 3 toques. Enter confirma; se conserva la protección contra doble cobro. | `3d42889` | `prueba_cobro_rapido.py` |
| **CP-FUN-18** | Falló | Defecto real: solo existía la cancelación total; RF 9 pide también devolver productos específicos. | `POST /api/ventas/{id}/devolver`: por renglón y cantidad, restituye a los lotes de origen la parte proporcional del consumo PEPS y manda a merma lo de lotes caducados; estado `devolucion_parcial` / `devuelta`; ventas netas = total − devuelto en historial, reportes, Panel y corte de caja; confirmación Sí/No. La restitución es común con la cancelación. | `a718dba` | `prueba_devolucion_parcial.py` (Café americano + Panqué → devolver el Panqué: neto −$35.00; segundo caso con lote caducado → merma) |
| **CP-IMP-02** | Falló | Defecto real de implementación: varios controladores consultaban y escribían en la BD; el frontend repetía reglas de negocio (stock de la comanda, límite de $100 de mermas, días de alerta). | Capa de Servicios para inventario, catálogos, usuarios, panel/semáforo, reportes, bitácora y respaldos; controladores delgados divididos por módulo con **las mismas URLs**; errores de negocio sin depender de HTTP. Nuevos `POST /api/ventas/validar-comanda`, `POST /api/almacen/mermas/previsualizar` (el costo solo llega al Administrador) y `nivel_alerta` calculado en el backend. | `950e36b` … `e0d38d9` | `prueba_capas.py` (y las otras 20 pruebas, sin cambios de comportamiento) |
| **CP-IMP-03** | Falló | La bitácora era de solo lectura en la aplicación, pero un usuario de MySQL con permisos amplios podía modificarla. | Triggers `BEFORE UPDATE` y `BEFORE DELETE` que rechazan cualquier cambio (`La bitácora es de solo lectura`), para MySQL y SQLite, creados por la migración y en `estructura.sql`. README: usuario de MySQL dedicado con permisos tabla por tabla. Ver respuesta en la sección 3.3. | `6b79b4e` | `prueba_bitacora_inmutable.py` (verificado también en MySQL 8: error 1644) |
| **CP-FUN-07** | Falló | **No es un defecto** del flujo descrito: los productos sin stock se bloquean antes de agregarlos (RF 7.1), por eso no se llega al cobro. Al probarlo directamente contra el API **sí se encontró un defecto distinto con SQLite** (ver DEF-EQ-01). | Se dejó evidencia automatizada de que el backend detiene el cobro (409), no descuenta nada y conserva la comanda; se agregó "Ajustar comanda". Ver respuesta en la sección 3.1. | `f4db9c0` | `prueba_stock_insuficiente.py` |
| **CP-FUN-19** | Falló | Igual que CP-FUN-07 (mismo comportamiento). | Igual que CP-FUN-07. | `f4db9c0` | `prueba_stock_insuficiente.py` |
| **CP-NFUN-05** | Falló | **No es un defecto**: no poder eliminar un insumo usado en recetas es la integridad referencial que se pidió (CP-NFUN-14 pasó). Sí había detalles de usabilidad: el botón "Eliminar" quedaba deshabilitado sin explicar y desactivar una cuenta desde "Editar" no pedía confirmación. | Un solo diálogo Sí/No para eliminar insumo, eliminar producto, cancelar venta, devolver productos y desactivar usuario. Cuando no se puede eliminar, el diálogo explica por qué ("Este insumo se usa en 3 recetas y tiene historial (…); puedes desactivarlo.") y ofrece **Desactivar**. Ver respuesta en la sección 3.2. | `065fefd` | `prueba_confirmaciones.py`, `prueba_catalogos_estado.py` |
| CP-FUN-01 (recomendación) | Pasó, con recomendación | RF 1 no pide correo, pero era obligatorio y único. | Correo **opcional**: vacío se guarda como NULL; si se captura se valida formato y unicidad. Login y recuperación siguen aceptando usuario o correo. | `b788182` | `prueba_usuarios_correo.py` |
| CP-FUN-03 (recomendación) | Pasó, con recomendación | Nombres de insumo con gramajes y duplicados confundían al armar recetas. | Nombres sin unidades sueltas ("Yogur natural (envase de 150 g)") y unidad base visible en todos los selectores ("… · pza"), con la ayuda "Cantidad en {unidad base} por porción". | `7e6a9a2`, `c925cd7` | `prueba_seed.py`, `prueba_unidades_selectores.py` |

### Defecto encontrado por el equipo de desarrollo durante las correcciones

| Id | Origen | Diagnóstico | Corrección | Commit | Prueba |
|---|---|---|---|---|---|
| **DEF-EQ-01** | Prueba de concurrencia de CP-FUN-07/19 | Con **SQLite** (plan B), 4 cobros simultáneos de un Latte (200 ml) se aceptaban con solo 300 ml de leche: el driver de SQLite no abre la transacción hasta el primer INSERT/UPDATE e ignora `SELECT … FOR UPDATE`, así que todos los cobros leían el mismo saldo (actualización perdida) y se vendía de más. Con **MySQL 8** el bloqueo funcionaba correctamente. | En SQLite cada transacción empieza con `BEGIN IMMEDIATE` (con espera de hasta 15 s si la base está ocupada): los cobros se serializan igual que con `FOR UPDATE` en MySQL. Los saldos nunca quedan negativos ni se vende de más. | `e66339f` | `prueba_stock_insuficiente.py` (rondas de 2, 4 y 6 cobros simultáneos; también ejecutada contra MySQL 8) |

### Ajuste adicional

| Id | Motivo | Cambio | Commit | Prueba |
|---|---|---|---|---|
| CP-FUN-14 (pasó) | El Diseño v2.1 (Módulo 8) relaciona el corte de caja con la clase Cajero y CP-FUN-14 lo verifica. Al agregar el corte de caja del RF 9 se mantuvo ese comportamiento. | El Barista/Cajero cierra el corte desde Caja (efectivo esperado, efectivo contado, diferencia, confirmación Sí/No); el Administrador lo consulta y también puede cerrarlo desde Ventas. | `f32b815` | `prueba_devolucion_parcial.py` |

### Orden del repositorio (hallazgos de la revisión previa, sin caso de prueba)

| Tema | Cambio | Commit |
|---|---|---|
| Estados de lote mezclados ("Disponible" / "Vigente") | Unificados a Vigente / Agotado / Caducado, con migración de las filas existentes. | `c32d3cf`, `72a7a45` |
| Datos de prueba duplicados y `datos_prueba.sql` | `seed.py` es la única fuente: un insumo por concepto, Panqué de mantequilla y ventas reales con consumo PEPS. (`datos_prueba.sql` no existía en el repositorio.) | `7e6a9a2`, `b3ee60b` |
| Catálogo simulado en Caja | Eliminado: sin backend, Caja avisa y no permite cobrar. | `1a7f8b0` |
| Bases ya existentes | `migraciones.py`, idempotente, para MySQL y SQLite. | `72a7a45` |
| Ejecución de pruebas | `correr_todas.py`. | `bd55d4b` |

---

## 2. Notas sobre la matriz recibida

- **CP-FUN-02** aparece con el estado **"Paso"** (sin acento). Por eso el resumen de la matriz
  cuenta **44 casos ejecutados en lugar de 45** (34 pasaron y 10 fallaron): el caso sí se ejecutó y
  su resultado es "Pasó".
- La matriz hace referencia a **CP-INT-08**, que no existe en la lista de casos. Sugerimos revisar
  si se trata de otro identificador.

---

## 3. Respuestas formales al equipo evaluador

### 3.1 CP-FUN-07 y CP-FUN-19 · "No es posible detener el cobro"

Estimado equipo evaluador:

Gracias por documentar este caso. Coincidimos en que no fue posible llegar al cobro con
inventario insuficiente, y queremos explicar por qué ese comportamiento es el que exige el SRS:

- **RF 7.1** pide que la pantalla de Caja "resalte visualmente los productos bloqueados por stock
  insuficiente". El sistema va un paso antes: un producto que ya no alcanza (considerando los
  insumos que comparte con lo que ya está en la comanda) se muestra deshabilitado y no se puede
  agregar. Esto evita que el cajero arme una comanda que no se podrá cobrar.
- **RF 7** pide que, si el inventario es insuficiente, el sistema "detenga el cobro, no descuente
  insumos y conserve la comanda intacta". Esa validación existe en el backend, dentro de la misma
  transacción del cobro, y es la que protege cuando el inventario cambia entre que se arma la
  comanda y se cobra (otro cajero vendió, se registró una merma).

Como evidencia agregamos la prueba automática `prueba_stock_insuficiente.py`, que envía
directamente al API una comanda de Capuchino + Latte con solo 300 ml de leche (se necesitan
350 ml) y comprueba que:

1. La respuesta es **409** con el mensaje de negocio "Inventario insuficiente. No se realizó el
   cobro." y el detalle del insumo que falta.
2. **No se crea la venta**, **no cambia ningún lote** y **no se escribe** en
   `detalle_consumo_peps`, en movimientos de inventario ni en la bitácora.
3. Con varios cobros simultáneos que juntos exceden el stock, solo pasan los que caben y el resto
   recibe 409; los saldos nunca quedan negativos.
4. En la pantalla, ante un 409, **la comanda se conserva intacta**, se indica qué insumo falta y
   se ofrece el botón "Ajustar comanda a lo disponible".

Al preparar esta evidencia encontramos además un defecto real que no estaba en la matriz: con
SQLite, cobros **simultáneos** podían vender de más (DEF-EQ-01). Ya está corregido y la misma
prueba lo cubre. Les agradecemos el caso, porque llevó a encontrarlo.

### 3.2 CP-NFUN-05 · Confirmación Sí/No

Estimado equipo evaluador:

El caso no pudo completarse porque el sistema no permitió eliminar un insumo que se usa en
recetas. Ese es el comportamiento esperado: **RF 14** pide confirmación explícita antes de
eliminar, y la integridad referencial que evaluó **CP-NFUN-14 (que pasó)** impide borrar un
registro con historial, porque se perderían recetas, lotes y movimientos ya registrados.

Tomamos la observación para mejorar la experiencia:

- Las cinco acciones que exigen confirmación (eliminar insumo, eliminar producto, cancelar venta,
  devolver productos y desactivar usuario) usan ahora **el mismo diálogo Sí/No**.
- Cuando algo no se puede eliminar, el botón "Eliminar" ya no queda deshabilitado sin más: abre
  el diálogo con la razón ("Este insumo se usa en 3 recetas y tiene historial (…); puedes
  desactivarlo.") y ofrece el botón **Desactivar**, que lo oculta sin perder su historial.
- Desactivar una cuenta desde "Editar usuario" también pide confirmación.

La eliminación de usuarios y un límite de usuarios no se implementan porque **RF 1** solo pide
desactivar cuentas.

### 3.3 CP-IMP-03 · Permisos (GRANT) sobre la bitácora

Estimado equipo evaluador:

En la propia matriz, la restricción por permisos (GRANT) se indicó como recomendación y no como
criterio de fallo. Aun así, **RF 13** dice que la bitácora "no puede ser alterada ni eliminada por
ningún usuario", y estuvimos de acuerdo en reforzarla a nivel de base de datos:

- Se agregaron **triggers** que rechazan cualquier `UPDATE` o `DELETE` sobre `bitacora`, para
  MySQL (`SIGNAL SQLSTATE '45000'`) y para SQLite (`RAISE(ABORT)`). Así la protección no depende de
  qué usuario de base de datos se use: incluso con permisos completos, la operación se rechaza con
  "La bitácora es de solo lectura". El sistema solo inserta.
- Para instalaciones que quieran además restringir permisos, el README incluye la sección
  "Usuario de MySQL dedicado". Una precisión técnica: en MySQL un `REVOKE` sobre una tabla no
  anula un `GRANT` otorgado a toda la base, así que el script otorga los permisos **tabla por
  tabla**, y en `bitacora` solo `SELECT, INSERT`.
- Si el usuario de MySQL no tiene el permiso `TRIGGER`, el sistema arranca igual y muestra en la
  consola el comando para otorgarlo.

---

## 4. Cómo reproducir

```bash
git checkout fix/matriz-pruebas
python3 -m pip install -r requirements.txt
python3 backend/pruebas/correr_todas.py         # todas las pruebas
./iniciar.sh                                     # el sistema con SQLite (Linux/macOS/Codespaces)
```

En Windows: `venv\Scripts\python backend\pruebas\correr_todas.py` e `iniciar.bat`. Una base ya
existente se actualiza sola al arrancar (`migraciones.py`); conviene respaldarla antes.

---

## 5. Fallas de las pruebas exploratorias del equipo

Rama `fix/bugs-exploratorios`, un commit y una prueba automática por punto.

| # | Falla | Corrección | Prueba |
|---|---|---|---|
| 1 | Recepción pedía "Costo unitario (unidad base)", pero PEPS, mermas y reportes lo dividían entre el factor (lo trataban como costo por unidad de compra). | Una sola convención: el costo se captura **por unidad de compra** del catálogo (lo que dice la factura, p. ej. $22 por L) y el costo por unidad base es costo ÷ factor, en una sola función (`costo_base_decimal`). `costo_unitario` pasa a `DECIMAL(12,4)` con migración. | `prueba_costo_lote.py` (leche $22/L, merma de 5 L = $110 → el Cajero necesita autorización) |
| 2 | Una unidad incompatible (kg para la leche) se guardaba sin convertir. | Solo se aceptan la unidad base, su múltiplo (kg ↔ g, L ↔ ml) o la unidad de compra del catálogo con su factor; cualquier otra → 400. El selector de Recepción muestra solo esas unidades. | `prueba_unidades_recepcion.py` (2 cja de "Vasos 12 oz" = 100 pza; leche con kg → 400) |
| 3 | El No. de factura `FAC-####` era obligatorio y RF 4 no lo pide (marcado en CP-FUN-04). | **Nota de recepción (opcional)**: texto libre de hasta 30 caracteres, sin repetirse para el mismo insumo si se captura; se sigue guardando en `numero_factura`. Ayuda bajo el campo Lote. | `prueba_nota_recepcion.py` |
| 4 | El diálogo de Eliminar de un insumo usado en productos activos ofrecía "Desactivar" (también bloqueado), y Desactivar decía "Esta acción no se puede deshacer". | Si lo usan productos activos, Eliminar y Desactivar solo informan: listan los productos y piden desactivarlos o cambiar sus recetas primero (`puede_desactivar` en el API; el 409 también los lista). En `menu.js` la nota de irreversible solo aparece con `irreversible: true` (eliminar, cancelar venta, devolución, cerrar corte, registrar merma). | `prueba_dialogos_insumos.py` |
| 5 | Tras actualizar, el navegador seguía usando `.js`/`.css` viejos (main.py solo evitaba la caché de los `.html`). | `.js` y `.css` con `Cache-Control: no-cache`: el navegador los revalida en cada carga (ETag → 304 si no cambiaron, versión nueva si sí). Los `.html` siguen con `no-store`. | `prueba_cache_estaticos.py` |
| 6 | Un Administrador podía desactivarse o quitarse el rol, y el sistema podía quedarse sin Administradores activos. | 400 con mensaje claro en el backend; `usuarios.js` deshabilita Desactivar en tu cuenta y en el único Administrador activo (con el motivo), fija rol y estado al editarte y valida antes de enviar. Se verificó el flujo del formulario: contraseña con símbolo → mensaje; sin símbolo → guarda. | `prueba_usuarios_admin.py` |
| 7 | Se podía cambiar la unidad base de un insumo con historial (500 g pasaban a leerse como 500 ml). | Si tiene lotes, recetas o movimientos, el cambio de `unidad_medida` → 409 con un mensaje que sugiere crear un insumo nuevo; `insumos.js` deshabilita el selector y lo explica. | `prueba_unidad_base_insumo.py` |
| 8 | Caja tenía tres pestañas fijas: los productos de "Panadería" y "Repostería" no aparecían y no se podían vender. | `productos-disponibles` devuelve `categorias` (las de los productos activos) y `caja.js` genera las pestañas con ellas (sin lista fija, nombres escapados, pestaña activa con `aria-pressed`). | `prueba_categorias_caja.py` |
| 9 | XSS: `semaforo.js` insertaba nombre, categoría, código, unidad y etiquetas sin escapar (tarjetas, filtros y modal). | Todo texto del backend pasa por `escaparHtml`; el color (que se usa como clase CSS) solo puede ser verde/amarillo/rojo y el id va como número. | `prueba_xss_semaforo.py` (insumo `<img src=x onerror=...>`: no queda ninguna etiqueta ni atributo inyectado) |
| 10 | `config.js` fijaba `PUERTO_API = "8000"`: con `PUERTO=8080` el login fallaba. | FastAPI responde `/servidor-api.js` (`window.SERVIDO_POR_FASTAPI = true`) y todas las páginas lo cargan antes de `config.js`; con esa marca `API_BASE = origin` sea cual sea el puerto. El puerto fijo solo se usa con `file://` y servidores estáticos externos. | `prueba_puerto_api.py` |
| 11 | Después de cerrar el corte del día se podía seguir cobrando, y ese efectivo quedaba fuera del corte. | **Decisión: un corte por día; una vez cerrado, el cobro de ese día se bloquea** (409 "El corte de hoy ya se cerró…", sin guardar la venta ni descontar inventario). Caja deshabilita Cobrar y muestra el aviso; los diálogos de cierre lo advierten. Se descartó permitir varios cierres por día porque el sistema no maneja turnos. **Ajuste:** el Administrador puede **reabrir el corte** desde Ventas (confirmación Sí/No, registro `CORTE_REABIERTO` en la bitácora); el cierre anterior se conserva como "reabierto", Caja vuelve a cobrar y el siguiente cierre recalcula con todas las ventas del día. Documentado en el README (RF 9). | `prueba_corte_bloquea_cobro.py`, `prueba_reabrir_corte.py` |
| 12 | Un número demasiado grande (monto recibido, cantidad, precio, costo) desbordaba su columna `DECIMAL` en MySQL y respondía 500. | `services/limites.py` concentra los máximos de negocio (cada uno cabe con holgura en su columna y en los valores calculados) y se validan antes de guardar con 400 legible, incluidos NaN/Infinity y los costos calculados de mermas y PEPS. Red de seguridad: un `DataError` de la base responde 400. | `prueba_limites.py` (también contra MySQL 8 en modo estricto) |
| 13 | Recepción aceptaba un costo negativo y un `id_proveedor` inexistente (en MySQL, error de integridad). | 400 legible en ambos casos, sin crear el lote; costo 0 y "Sin proveedor" se siguen aceptando. | `prueba_recepcion_validaciones.py` |
| 14 | Productos aceptaba nombres repetidos ("latte", "  LATTE "). | Mismo criterio que insumos, ahora para los dos: nombre con espacios colapsados y comparación sin distinguir mayúsculas (en Python, porque `LOWER()` de SQLite no convierte acentos: "AZÚCAR" ya no pasa); 400 con el nombre existente. | `prueba_nombres_duplicados.py` |
| 15 | Se aceptaba un nombre de usuario igual al correo de otra cuenta (login ambiguo) y cualquier rol desconocido se guardaba como Cajero. | Nombre de usuario sin «@» (400) y correo distinto del nombre de usuario de otra cuenta (409); las cuentas antiguas con «@» conservan su nombre. Rol solo Administrador o Cajero (400). Mismas reglas en `usuarios.js`. | `prueba_usuarios_nombre_rol.py` |
| 16 | `POST /api/almacen/mermas` devolvía `costo_perdida` aunque registrara un Cajero (RF 11.2). | El costo solo va en la respuesta al Administrador; la merma se sigue guardando con su costo. | `prueba_merma_sin_costo_cajero.py` (revisa recursivamente que ninguna respuesta del Cajero traiga costos) |

---

## 6. Verificación de seguridad y detalles sobre `main`

Rama `fix/seguridad-y-detalles`, un commit y una prueba automática por punto. La configuración
resultante está documentada en el README, sección 8 «Seguridad».

| # | Hallazgo | Corrección | Prueba |
|---|---|---|---|
| 1 | Sin `SECRET_KEY` los tokens se firmaban con una clave fija publicada en el repositorio: cualquiera podía fabricar un token de Administrador. | Sin la variable se genera una clave aleatoria (`secrets.token_urlsafe(48)`) en el primer arranque, se guarda en `backend/.clave_sesion` (0600, ignorado por git) y se reutiliza. Nunca hay una clave fija; los valores de ejemplo publicados se ignoran aunque se copien a `.env`. | `prueba_clave_sesion.py` (token firmado con la clave antigua → 401) |
| 2 | El código maestro por omisión `CAFE-MAESTRO-2026` estaba en README y `.env.ejemplo` y permitía cambiar la contraseña del Administrador desde el login. | Sin `CODIGO_MAESTRO` se genera uno aleatorio en el primer arranque, se guarda en `backend/.codigo_maestro` (0600, ignorado por git) y se muestra una sola vez en la consola con instrucciones. README y `.env.ejemplo` solo traen un ejemplo ficticio comentado, que además se ignora. Bitácora `RECUPERACION_CONTRASENA` / `RECUPERACION_FALLIDA` (con el motivo) en cada intento. | `prueba_codigo_maestro.py` |
| 3 | Cerrar sesión solo borraba el token del navegador: un token copiado seguía valiendo hasta caducar (**CP-FUN-20**). | `POST /api/auth/logout` y `usuario.version_sesion` (con migración y en `estructura.sql`): cada token lleva la versión y cerrar sesión la sube, así que el token anterior → 401. Cambiar la contraseña (edición o recuperación) también la sube. `menu.js` llama al logout (`keepalive`). Bitácora `SESION_CERRADA`. | `prueba_logout.py` |
| 4 | El login no limitaba los intentos fallidos ni los registraba. | 5 intentos fallidos por cuenta en 15 min → 429 «Demasiados intentos, espera unos minutos.» (aunque luego se escriba la contraseña correcta). Bitácora `SESION_FALLIDA` en cada fallo y `SESION_BLOQUEADA` al llegar al límite. | `prueba_intentos_login.py` |
| 5 | La columna Caducidad de Recepción mostraba «null» en los insumos no perecederos. | Muestra «No perecedero». | `prueba_caducidad_recepcion.py` |
| 6 | El semáforo redondeaba el porcentaje antes de clasificar (100.04 % salía rojo; 120.25 %, amarillo). | Clasifica con el porcentaje exacto (Decimal) y redondea solo para mostrarlo. | `prueba_semaforo_umbrales.py` |
| 7 | Con una contraseña corta el login respondía «contraseña de al menos 8 caracteres» y revelaba la regla (**CP-INT-05**). | Solo exige usuario y contraseña no vacíos; una contraseña corta da «Usuario o contraseña incorrectos.» y cuenta como intento fallido. Sin `minlength` en el campo del login. | `prueba_login_contrasena_corta.py` |
| 8 | Respaldos decía «formato .SQL» y «14 tablas». | «Guarda una copia completa de la información del sistema…»; el botón «Descargar .SQL» pasa a «Descargar copia». | `prueba_respaldos_texto.py` |

**Verificación con MySQL 8** (`./iniciar.sh mysql` sobre una base existente con el esquema
anterior, sin `usuario.version_sesion`): el primer arranque aplicó las migraciones pendientes,
entre ellas `usuario.version_sesion: columna agregada` (`INT NOT NULL DEFAULT 0`, 0 en las
cuentas existentes). El login respondió 200 para el Administrador y el Cajero, y un token usado
después de `POST /api/auth/logout` respondió 401 (`version_sesion` pasó de 0 a 1). El segundo
arranque no volvió a aplicar ninguna migración ni dio errores, generó la clave de sesión y el
código maestro y mostró el código una sola vez en la consola. «Olvidé mi contraseña» también
tiene límite de intentos, con un conteo aparte del login (`prueba_intentos_recuperacion.py`).
