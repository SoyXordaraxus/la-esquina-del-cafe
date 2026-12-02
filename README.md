# La Esquina del Café: Sistema de Control de Inventarios para Cafeterías

Sistema web local para una cafetería que controla el inventario de insumos por lotes
(PEPS: primero en caducar / primero en entrar), registra ventas desde la caja
descontando automáticamente los insumos de cada receta, avisa de caducidades y
existencias bajas, y genera reportes, bitácora y respaldos de la base de datos.
Funciona sin internet: el servidor corre en la misma computadora de la cafetería y
se usa desde el navegador.

**Materia:** Ingeniería de Software, grupo 6CM15, ESIME Culhuacán, Instituto Politécnico Nacional.
**Equipo 2**

---

## Contenido

1. [Equipo y roles](#1-equipo-y-roles)
2. [Funcionalidades principales](#2-funcionalidades-principales)
3. [Tecnologías](#3-tecnologías)
4. [Requisitos previos](#4-requisitos-previos)
5. [Instalación en Windows](#5-instalación-en-windows)
6. [Instalación en Linux, macOS o GitHub Codespaces](#6-instalación-en-linux-macos-o-github-codespaces)
7. [Usuarios de prueba y recuperación de contraseña](#7-usuarios-de-prueba-y-recuperación-de-contraseña)
    - [Reiniciar la base de datos de prueba](#reiniciar-la-base-de-datos-de-prueba)
8. [Variables de entorno](#8-variables-de-entorno)
    - [Seguridad](#seguridad)
9. [Roles y permisos](#9-roles-y-permisos)
10. [Estructura del proyecto](#10-estructura-del-proyecto)
11. [Pruebas](#11-pruebas)
    - [Migraciones de bases existentes](#migraciones-de-bases-existentes)
    - [Estados de lote](#estados-de-lote)
12. [Respaldos](#12-respaldos)
13. [Solución de problemas comunes](#13-solución-de-problemas-comunes)
14. [Flujo de trabajo con Git](#14-flujo-de-trabajo-con-git)

---

## 1. Equipo y roles

| Integrante | Rol |
|---|---|
| Alan Osvaldo Vázquez García | Gestor de Proyectos |
| Oscar Francisco Villeda Caracheo | Desarrollador |
| Nicolás Jiménez Fernando | Analista de Negocio |
| Marielle Estefanya Linares Morales | Diseñadora UX/UI |
| Andrés Mosso Gómez | Ingeniero de Pruebas / QA |

---

## 2. Funcionalidades principales

| Módulo (pantalla) | Qué hace | RF |
|---|---|---|
| Inicio de sesión (`login.html`) | Login con usuario o correo y contraseña; sesión con token firmado y menú según el rol. Recuperación de contraseña con código maestro. | RF 1, 1.1; RNF 1 |
| Panel principal (`inicio.html`) | Ventas netas y tickets del día; la tarjeta «Próximos a caducar» cuenta solo los lotes que vencen en 5 días o menos y no están caducados (la misma cifra «por vencer» de Caducidades); alertas de caducidad y de existencias (con su nivel: caducado, urgente, preventivo, stock bajo) y botones que llevan a la acción (reabastecer, registrar merma, ver lote). | RI 1; RF 9, 10 |
| Caja (`caja.html`) | Comanda y **cobro rápido en 3 toques** (ver abajo). Muestra qué productos se pueden vender según el stock compartido entre recetas; el backend vuelve a validar el stock y descuenta los insumos por PEPS en una sola transacción. Avisos sin ventanas que haya que cerrar. Si el cobro se rechaza por falta de insumos, la comanda se conserva y "Ajustar comanda" la reduce a lo disponible (lo calcula el backend). Botón **Corte de caja** para el cierre del día por el Barista/Cajero. | RF 7; RI 2; RNF 2, 3, 6 |
| Recepción (`recepcion.html`) | Entrada de lotes con **Lote** (código impreso por el proveedor en el empaque, p. ej. LA-011126; identifica el grupo con la misma caducidad y es único por insumo), proveedor, **costo por unidad de compra** (el precio de la factura, p. ej. $22 por L; el costo por unidad base es costo ÷ factor de conversión), caducidad (no puede ser pasada) y **Nota de recepción (opcional)**: texto libre corto (máx. 30); puede repetirse, también para el mismo insumo (una misma factura puede traer dos lotes de leche con distinta caducidad: cada uno con su código de lote y la misma nota); lo único que no se repite por insumo es el código de lote; se guarda en `numero_factura` (Diseño v2.1). RF 4 no pide factura. Convierte a la unidad base y solo acepta la unidad base, su múltiplo (kg ↔ g, L ↔ ml) o la unidad de compra del catálogo con su factor (1 cja = 50 pza); el selector muestra solo esas. La **Fecha de recepción** se muestra como texto de solo lectura (fecha y hora actuales del negocio): la asigna el sistema con su reloj al guardar y nadie puede editarla; la tabla de lotes la muestra en su propia columna. | RF 2, 4, 4.1; RNF 5 |
| Mermas (`mermas.html`) | Baja de insumos por motivo de catálogo. Si la pérdida supera $100.00 MXN se pide la contraseña de un Administrador activo, sin importar el rol de quien la registre (también al propio Administrador); con $100.00 o menos no se pide. Máximo 5 contraseñas incorrectas en 15 minutos por usuario (luego «Demasiados intentos, espera unos minutos.» en el modal); cada intento fallido queda en la bitácora. El Cajero no ve el monto exacto (el costo ni siquiera llega a su navegador: el backend solo le dice si hará falta la autorización). | RF 11, 11.1, 14; RI 4 |
| Inventario / Semáforo (`semaforo.html`) | Existencias por insumo contra su mínimo de reposición: verde (más de 120 %), amarillo (más de 100 % y hasta 120 %), rojo (100 % o menos). Con umbral mínimo 0 no hay porcentaje: se muestra «Sin mínimo», verde si hay existencias y rojo si no hay (0 ≤ 0), igual que la alerta de stock bajo del Panel. Excluye lotes caducados o agotados, usa la misma existencia vigente que Caja, Panel y Caducidades, y se actualiza solo (al volver a la pestaña y cada 15 s). | RF 10; RI 3 |
| Caducidades (`caducidades.html`) | Lotes por vencer (alerta hasta 5 días antes). La caducidad de todos los lotes se revisa cada vez que el sistema se inicia y una vez al día (al cambiar el día del negocio): un lote pasa a "Caducado" cuando la fecha actual es posterior a su caducidad (si caduca hoy sigue Vigente todo el día) y la bitácora registra cuántos lotes caducaron. Los que llegan a 0 pasan a "Agotado". | RF 5, 6; RI 1 |
| Insumos (`insumos.html`) | Catálogo maestro: unidad base, unidad de compra (kg, L, cja, paq, g, ml o pza), factor de conversión, mínimo de reposición. Con kg sobre g o L sobre ml el factor es siempre 1000 (se llena solo y no se puede editar; el backend rechaza otro valor), así la cantidad recibida y el costo por unidad base cuadran. Editar, activar/desactivar y eliminar con confirmación. | RF 2, 14; RNF 5 |
| Productos (`productos.html`) | Productos de venta con su receta (insumos y cantidades). Cambiar el precio no altera las ventas ya registradas. | RF 3, 14; RNF 5 |
| Ventas (`ventas.html`) | Historial con tarjetas de ventas brutas, cancelaciones/devoluciones y netas; detalle (precio cobrado e insumos descontados por lote); **cancelación** de la venta completa o **devolución de productos específicos** solo por el Administrador, con motivo de catálogo y confirmación Sí/No; consulta y cierre del corte de caja. | RF 3, 9, 14; RNF 5 |
| Reportes (`reportes.html`) | Reportes de ventas, consumo de insumos y mermas por periodo; exportación a PDF y CSV (para Excel), generados localmente. | RF 12; RNF 7 |
| Usuarios (`usuarios.html`) | Alta y edición de usuarios (Administrador / Cajero), activar/desactivar con confirmación; correo opcional; contraseñas de al menos 8 caracteres, solo letras y números (sin símbolos ni espacios). | RF 1, 14; RNF 1 |
| Bitácora (`bitacora.html`) | Registro de solo lectura de inicios de sesión, cambios de catálogo, ventas, cancelaciones, devoluciones, cortes, mermas, respaldos, etc. La base de datos rechaza cualquier modificación o borrado (triggers). | RF 13 |
| Respaldos (`respaldos.html`) | Respaldo `.sql` manual, diario a una hora programada y al cerrar el sistema; copia a unidad externa e histórico de 30 días. | RF 15 |

Todos los textos, menús y alertas usan el vocabulario del negocio (insumo, receta, comanda,
merma, lote) y nunca los términos técnicos tabla, campo, consulta, llave, índice ni «base de
datos» (en pantalla se dice «copia de seguridad» o «información del sistema») (RNF 4);
en el Semáforo los insumos se llaman «insumos» (producto es lo que se vende).
`prueba_terminologia.py` lo revisa en todo el frontend y en los mensajes del backend.

### Devolución de productos y corte de caja (RF 9)

- **Devolver productos** (Ventas → Devolver, solo Administrador): se eligen los renglones y
  cuántas unidades; los insumos regresan al **mismo lote** del que salieron (proporcional a lo
  devuelto). Si ese lote ya caducó, esa parte se registra como **merma** con motivo "Caducidad".
  La venta no se elimina: queda en `devolucion_parcial` o, si se devolvió todo, en `devuelta`
  (distinto de `cancelada`). En pantalla los estados se llaman como en el SRS v1.2 (RF 7 CA2,
  RF 9 CA3): `completada` → **Finalizada**, `devolucion_parcial` → **Con devolución**,
  `devuelta` → **Con devolución (total)**, `cancelada` → **Cancelada**; en la base se guardan
  igual que antes. El reporte de ventas cuenta las **Ventas finalizadas**. Ventas netas = total − devuelto, en el historial, los reportes, el
  Panel y el corte.
- **Historial de un día**: al filtrar por fecha, la lista y las tarjetas (ventas brutas,
  cancelaciones y devoluciones, netas) toman **todas** las ventas de ese día, sin límite, así que
  cuadran con el corte de caja y con el reporte de ventas aunque haya más de 100 tickets. La tabla
  se muestra de 100 en 100 con "Mostrar más"; las tarjetas siempre suman el día completo. El botón
  "Últimas 100" (sin fecha) muestra las 100 ventas más recientes, como antes.
- **Corte de caja**: el Barista/Cajero lo cierra desde Caja ("Corte de caja") y el
  Administrador lo consulta (y también puede cerrarlo) desde Ventas. Efectivo esperado =
  ventas en efectivo − cancelaciones en efectivo − devoluciones en efectivo (por fecha de la
  venta); se captura el efectivo contado, se confirma Sí/No y se guarda la diferencia con el
  responsable. **Un corte por día: una vez cerrado, el cobro de ese día queda bloqueado**
  (Caja muestra "El corte de hoy ya se cerró" y deshabilita Cobrar; el API responde 409). Así el
  efectivo contado siempre corresponde a todas las ventas del día. Se eligió esto en lugar de
  varios cierres por día porque el sistema no maneja turnos; el cobro se habilita al día siguiente
  o cuando el **Administrador reabre el corte** desde Ventas ("Reabrir corte", con confirmación
  Sí/No y registro en la bitácora). El cierre anterior se conserva como "reabierto" y el siguiente
  cierre recalcula con todas las ventas del día. Caja detecta la reapertura sola (revisa cada 30 s
  mientras el corte está cerrado).

### Cobro rápido en Caja (RNF 3: máximo 3 interacciones)

Una venta de un solo producto se completa en **3 toques con cualquier forma de pago**; el
aviso de "Venta registrada" (con el cambio) desaparece solo, no hay que cerrarlo.

| Forma de pago | Toques | Secuencia |
|---|:---:|---|
| Efectivo, pago exacto | 3 | producto → **Cobrar** → **Pago exacto** |
| Tarjeta externa | 3 | producto → **Cobrar** → **Tarjeta** |
| Efectivo con billete y cambio | 3 | producto → **Cobrar** → **$50 / $100 / $200 / $500** (solo se habilitan los que alcanzan; el cambio sale en el aviso) |
| Otro monto (caso especial) | 4–5 | producto → **Cobrar** → "Otro monto o forma de pago" → capturar monto → **Confirmar pago** (o Enter) |

Un doble toque no cobra dos veces: mientras se registra la venta, los botones de cobro se
deshabilitan.

---

## 3. Tecnologías

**Backend** (Python, ver `requirements.txt`):

| Paquete | Para qué se usa |
|---|---|
| FastAPI | API REST y servidor de las páginas del frontend |
| Uvicorn | Servidor ASGI que ejecuta FastAPI |
| SQLAlchemy | ORM y conexión a la base de datos |
| PyMySQL + cryptography | Controlador de MySQL 8 (cryptography es necesario para la autenticación de MySQL 8) |
| python-jose[cryptography] | Tokens de sesión JWT (HS256) |
| tzdata | Zonas horarias (necesario en Windows para `America/Mexico_City`) |
| fpdf2 | Reportes en PDF |
| httpx | Lo usa el `TestClient` de FastAPI en las pruebas |

Las contraseñas se guardan con PBKDF2-SHA256 de la biblioteca estándar de Python (`hashlib`).

**Base de datos:** MySQL 8 (principal) o SQLite (plan B, incluido en Python).

**Frontend:** HTML, CSS y JavaScript sin frameworks ni CDNs (funciona sin internet). Los
iconos son SVG escritos en `menu.js`. FastAPI sirve el frontend en el mismo puerto que el API.

---

## 4. Requisitos previos

- **Python 3.12 o superior**: <https://www.python.org/downloads/>. En Windows, durante la
  instalación marca **"Add python.exe to PATH"**.
- **MySQL 8**: en Windows, con el instalador oficial (MySQL Installer, opción "Server only"
  o "Developer Default"). Anota la contraseña de `root` que elijas.
  Si no puedes instalar MySQL, el sistema también corre con SQLite (ver `iniciar.bat sqlite`).
- **Git** (solo si vas a clonar el repositorio; si recibiste el `.zip` no hace falta):
  <https://git-scm.com/downloads>.
- **Docker** (opcional): solo para `./iniciar.sh mysql` en Linux, macOS o Codespaces, que
  levanta MySQL en un contenedor.

---

## 5. Instalación en Windows

Todo se hace en una terminal (`cmd` o PowerShell) dentro de la carpeta donde quieras el proyecto.

**1. Obtener el proyecto**

*Opción A: recibiste el proyecto en un `.zip` (por ejemplo, en USB).* No necesitas Git.
Clic derecho al `.zip` → **Extraer todo**, entra a la carpeta extraída (la que contiene
`iniciar.bat`) y abre ahí una terminal: en el Explorador escribe `cmd` en la barra de
direcciones y presiona Enter.

*Opción B: tienes acceso al repositorio en GitHub.*

```bat
git clone https://github.com/SoyXordaraxus/la-esquina-del-cafe.git
cd la-esquina-del-cafe
```


**2. Crear el entorno virtual e instalar dependencias**

```bat
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
```

No hace falta "activar" el entorno: `iniciar.bat` usa `venv\Scripts\python` automáticamente.

**3. Configurar el archivo `.env`**

```bat
copy .env.ejemplo .env
notepad .env
```

Cambia como mínimo `DATABASE_URL` con tu usuario y contraseña de MySQL, por ejemplo:

```
DATABASE_URL=mysql+pymysql://root:MiClaveDeMySQL@127.0.0.1:3306/la_esquina_del_cafe
```

La base `la_esquina_del_cafe` **se crea sola** la primera vez (con `root` hay permiso para
crearla) y se llena con los datos iniciales de `backend/seed.py`. Escribe los valores sin
espacios alrededor del `=` y sin comillas.

> **Equipo de pruebas:** el archivo `.env` no viene en el `.zip`; créalo con los comandos de
> arriba. En `DATABASE_URL` pon la contraseña de `root` de **tu** MySQL. Si prefieres no
> cambiarla, la contraseña que usó el equipo en sus pruebas es `sixseven`; en ese caso
> la línea queda así:
>
> ```
> DATABASE_URL=mysql+pymysql://root:sixseven@127.0.0.1:3306/la_esquina_del_cafe
> ```

**4. Arrancar**

Doble clic en **`iniciar.bat`**, o desde la terminal:

| Comando | Qué hace |
|---|---|
| `iniciar.bat` | Modo normal: MySQL local según `DATABASE_URL` de `.env`. |
| `iniciar.bat reset` | Borra la base MySQL, la vuelve a poblar y arranca (pide escribir `SI` para confirmar). |
| `iniciar.bat sqlite` | Plan B sin MySQL: usa `backend\esquina.db` (la crea si no existe). |
| `iniciar.bat sqlite reset` | Borra `backend\esquina.db`, la vuelve a poblar y arranca. |
| `iniciar.bat reiniciar` / `iniciar.bat sqlite reiniciar` | Reinicia la base de prueba con el seed actual, con respaldo previo, y no arranca el servidor (ver [Reiniciar la base de datos de prueba](#reiniciar-la-base-de-datos-de-prueba)). |

`iniciar.bat` revisa que estén las dependencias, que MySQL responda, que el puerto esté libre
y que la base tenga datos; luego arranca el servidor en el puerto 8000 y abre el navegador en
<http://127.0.0.1:8000/login.html>. Si algo falla, muestra el motivo en español y espera una
tecla antes de cerrar la ventana.

Para apagar el sistema presiona **Ctrl+C** en la ventana negra. El respaldo "al cerrar" se
genera tanto con Ctrl+C como al cerrar la ventana con la X, al cerrar sesión o al apagar
Windows (en esos casos Windows da unos 5 segundos; la copia se hace en ese tiempo).

La documentación interactiva del API queda en <http://127.0.0.1:8000/docs>.

### Usuario de MySQL dedicado (opcional, recomendado)

La bitácora (RF 13) está protegida con triggers que rechazan cualquier `UPDATE` o `DELETE`
(`La bitácora es de solo lectura`); el sistema los crea solo al arrancar (`migraciones.py`).
Si el usuario de MySQL no tiene el permiso `TRIGGER`, el sistema arranca igual y muestra un
aviso en la consola; para crearlos, ejecuta una vez como `root`:
`GRANT TRIGGER ON la_esquina_del_cafe.* TO 'usuario'@'localhost';` y reinicia.

Para el uso diario conviene un usuario que **no pueda modificar ni borrar la bitácora**.
Ojo: en MySQL un `REVOKE` sobre una tabla no anula un `GRANT` dado a toda la base, así que
los permisos se otorgan **tabla por tabla**, y en `bitacora` solo `SELECT, INSERT`:

```sql
CREATE USER 'cafe_app'@'localhost' IDENTIFIED BY 'UnaClaveSegura2026';
GRANT SELECT, INSERT, UPDATE, DELETE ON la_esquina_del_cafe.usuario               TO 'cafe_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON la_esquina_del_cafe.proveedor             TO 'cafe_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON la_esquina_del_cafe.insumo                TO 'cafe_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON la_esquina_del_cafe.lote_insumo           TO 'cafe_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON la_esquina_del_cafe.producto              TO 'cafe_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON la_esquina_del_cafe.receta                TO 'cafe_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON la_esquina_del_cafe.venta                 TO 'cafe_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON la_esquina_del_cafe.detalle_venta         TO 'cafe_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON la_esquina_del_cafe.detalle_consumo_peps  TO 'cafe_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON la_esquina_del_cafe.movimiento_inventario TO 'cafe_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON la_esquina_del_cafe.merma                 TO 'cafe_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON la_esquina_del_cafe.corte_caja            TO 'cafe_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON la_esquina_del_cafe.alerta_inventario     TO 'cafe_app'@'localhost';
GRANT SELECT, INSERT                 ON la_esquina_del_cafe.bitacora              TO 'cafe_app'@'localhost';
```

Con este usuario el sistema funciona normalmente, pero no puede crear tablas, columnas ni
triggers: primero prepara o actualiza la base con `root` (`iniciar.bat` una vez, o
`python preparar.py bd`) y después cambia `DATABASE_URL` en `.env` a `cafe_app`. Los
respaldos de MySQL no incluyen los triggers: al restaurar uno, el sistema los vuelve a crear
al arrancar (con un usuario que tenga el permiso `TRIGGER`).

---

## 6. Instalación en Linux, macOS o GitHub Codespaces

Si recibiste el `.zip`, descomprímelo (`unzip la-esquina-del-cafe-main.zip`), entra a la
carpeta y empieza desde `python3 -m venv venv`. Si vas a clonar:

```bash
git clone https://github.com/SoyXordaraxus/la-esquina-del-cafe.git
cd la-esquina-del-cafe
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
./iniciar.sh
```

En Codespaces Python ya viene instalado; puedes saltarte el `venv` e instalar con
`python3 -m pip install -r requirements.txt`.

`iniciar.sh` tiene estos modos:

| Comando | Qué hace |
|---|---|
| `./iniciar.sh` | SQLite en `backend/esquina.db`; la crea y la puebla si no existe. |
| `./iniciar.sh reset` | SQLite: borra la base, la vuelve a poblar y arranca. |
| `./iniciar.sh mysql` | MySQL 8 en Docker (contenedor `mysql-cafe`, base `la_esquina_del_cafe`, usuario `cafe` / `cafe1234`); lo crea o lo enciende si hace falta y puebla la base si está vacía. |
| `./iniciar.sh mysql reset` | MySQL en Docker: borra la base, la vuelve a poblar y arranca. |
| `./iniciar.sh reiniciar` / `./iniciar.sh mysql reiniciar` | Reinicia la base de prueba con el seed actual, con respaldo previo, y no arranca el servidor (ver [Reiniciar la base de datos de prueba](#reiniciar-la-base-de-datos-de-prueba)). |

El servidor queda en el puerto 8000 (cámbialo con `PUERTO=8001 ./iniciar.sh`) con recarga
automática al guardar cambios (`--reload`). En Codespaces el script imprime la dirección del
puerto reenviado. Ctrl+C apaga el servidor (el contenedor de MySQL se queda encendido).

`iniciar.sh` define `DATABASE_URL` por su cuenta y **no lee `.env`**. Para las demás
variables, expórtalas antes de correrlo:

```bash
export HORA_RESPALDO=22:00
export RUTA_RESPALDO_EXTERNO=/media/usb/respaldos
./iniciar.sh mysql
```

En Windows con Git Bash, `iniciar.sh` también detecta `venv\Scripts\python`.

---

## 7. Usuarios de prueba y recuperación de contraseña

`seed.py` crea estos usuarios (se puede entrar con el **correo** o con el **nombre de usuario**):

| Rol | Correo | Nombre de usuario | Contraseña |
|---|---|---|---|
| Administrador | `admin@esquinadelcafe.mx` | `Andres Mosso` | `admin123` |
| Cajero | `osvaldo@esquinadelcafe.mx` | `Osvaldo Vazquez` | `cajero123` |

No existe un usuario llamado `admin`: usa el correo. Al crear usuarios nuevos el correo es
opcional; si se captura, debe ser válido y no repetirse.

**Datos de prueba: una sola fuente.** Todos los datos iniciales (usuarios, proveedor,
insumos, lotes, productos con receta, ventas y mermas) salen de `backend/seed.py`; no hay
otro script SQL de datos. Incluye un insumo por concepto (sin unidades en el nombre; las
presentaciones van entre paréntesis, p. ej. "Yogur natural (envase de 150 g)"), el producto
**Panqué de mantequilla** ($35.00: harina 50 g, mantequilla 20 g, azúcar 25 g, huevo 0.5 pza)
que usó el equipo evaluador, y tres ventas reales del turno registradas con el mismo servicio
de Caja (con detalle y consumo PEPS).

**Administradores:** un Administrador no puede desactivar su propia cuenta ni quitarse el rol, y
siempre debe quedar al menos un Administrador activo (el sistema lo rechaza con un mensaje).
El nombre de usuario no puede contener «@» (se confundiría con un correo al iniciar sesión) y el
rol solo puede ser Administrador o Cajero.

**Recuperar contraseña:** en el login, "¿Olvidaste tu contraseña?" pide el usuario o correo,
el **código maestro** del establecimiento y la nueva contraseña (alfanumérica, mínimo 8
caracteres). El código maestro es el valor de `CODIGO_MAESTRO`; si no está definido, el
sistema genera uno aleatorio en el primer arranque, lo muestra **una sola vez** en la consola
y lo guarda en `backend/.codigo_maestro` (ver [Seguridad](#seguridad)). Cada intento, exitoso
o fallido, queda registrado en la bitácora (`RECUPERACION_CONTRASENA` / `RECUPERACION_FALLIDA`).
No se puede recuperar la contraseña de una cuenta desactivada.

### Reiniciar la base de datos de prueba

Las migraciones (`migraciones.py`) actualizan el **esquema** de una base existente, pero no
cambian sus **datos**: si tu base se creó con un seed anterior, seguirás viendo los insumos y
ventas de entonces (por ejemplo "Leche entera 1 L" o ventas de pruebas manuales) y no
aparecerán los datos nuevos (como el Panqué de mantequilla). Para dejarla igual que una base
recién creada:

| Sistema | SQLite | MySQL |
|---|---|---|
| Linux / macOS / Codespaces | `./iniciar.sh reiniciar` | `./iniciar.sh mysql reiniciar` (contenedor Docker) |
| Windows | `iniciar.bat sqlite reiniciar` | `iniciar.bat reiniciar` (MySQL de `.env`) |
| Directo (desde `backend/`, con `DATABASE_URL` definida) | `python3 preparar.py reiniciar` | `python3 preparar.py reiniciar` |

**Cuándo usarlo:** después de actualizar el seed (al traer cambios de `seed.py` con `git pull`)
o antes de una demostración, para empezar con los datos de prueba limpios.

> **Atención: borra todos los datos actuales de la base** (ventas, lotes, mermas, usuarios
> creados a mano, bitácora). Antes de borrar pide escribir `SI` y guarda un respaldo.

Qué hace, en orden:

1. Pide escribir `SI` para continuar (con `--sin-confirmar` no pregunta, p. ej.
   `./iniciar.sh reiniciar --sin-confirmar`). Cualquier otra respuesta cancela sin tocar nada.
2. Guarda un respaldo de la base actual en `backend/backups/`:
   - SQLite: copia del archivo, `esquina_antes_de_reiniciar_<AAAAMMDD_HHMMSS>.db`.
   - MySQL: volcado `.sql` (el mismo que genera la pantalla Respaldos),
     `esquina_antes_de_reiniciar_<AAAAMMDD_HHMMSS>.sql`.

   Si el respaldo falla, se detiene sin borrar nada. Nunca sobrescribe ni borra respaldos
   existentes ni la carpeta `backend/backups/`. Estos archivos no aparecen en la pantalla
   Respaldos ni les aplica la retención de 30 días: bórralos a mano cuando ya no los necesites.
3. Borra la base, la crea vacía, corre `seed.py` (datos iniciales, incluidas las ventas del
   turno) y aplica las migraciones.
4. Termina **sin arrancar el servidor**: arráncalo después con `./iniciar.sh` (o
   `iniciar.bat`, con el mismo motor). Si el servidor estaba encendido, apágalo antes con Ctrl+C.

Para volver a los datos anteriores: en SQLite, con el servidor apagado, copia el `.db` del
respaldo sobre `backend/esquina.db`; en MySQL, importa el `.sql` (por ejemplo con
`mysql -u cafe -p la_esquina_del_cafe < backend/backups/esquina_antes_de_reiniciar_....sql`).

`reset` (`./iniciar.sh reset`, `iniciar.bat sqlite reset`) sigue existiendo para borrar y
arrancar en un paso, pero **no** saca respaldo; para bases con datos que importen usa `reiniciar`.

---

## 8. Variables de entorno

En Windows se escriben en `.env` (ver `.env.ejemplo`); en Linux/macOS se exportan en la terminal.

| Variable | Para qué sirve | Por omisión | Ejemplo |
|---|---|---|---|
| `DATABASE_URL` | Conexión a la base de datos. Obligatoria (los scripts de arranque la definen en modo SQLite y en `iniciar.sh mysql`). | — | `mysql+pymysql://root:clave@127.0.0.1:3306/la_esquina_del_cafe` · `sqlite:///./esquina.db` |
| `SECRET_KEY` | Clave para firmar los tokens de sesión. Normalmente no se define: el sistema genera una aleatoria en el primer arranque y la guarda en `backend/.clave_sesion` (no se sube a git). | aleatoria local | texto largo y aleatorio |
| `CODIGO_MAESTRO` | Código para recuperar contraseñas desde el login. Si no se define, se genera uno aleatorio en el primer arranque, se muestra una sola vez en la consola y se guarda en `backend/.codigo_maestro`. Los valores de ejemplo publicados se ignoran. | aleatorio local | `EJEMPLO-NO-FUNCIONA` (ficticio, se ignora) |
| `TZ_NEGOCIO` | Zona horaria del negocio: define "hoy", los filtros por día y las horas mostradas. En la base todo se guarda en UTC. | `America/Mexico_City` | `America/Monterrey` |
| `SESION_HORAS` | Horas que dura una sesión antes de pedir login otra vez. | `12` | `8` |
| `HORA_RESPALDO` | Hora del respaldo diario (`HH:MM`, hora del negocio). Si el equipo está apagado a esa hora, el respaldo se hace al arrancar. Un valor inválido usa 23:00. **La hora guardada desde la pantalla Respaldos tiene prioridad.** | `23:00` | `22:30` |
| `RUTA_RESPALDO_EXTERNO` | Carpeta de la unidad externa donde se copia cada respaldo, con retención de 30 días. **La carpeta debe existir**: no se crea sola, para no escribir en el disco interno cuando la USB no está conectada. Si no está definida o no está disponible, el respaldo queda solo en local y se registra un aviso. **La carpeta guardada desde la pantalla Respaldos tiene prioridad.** | sin definir | `E:\RespaldosCafe` · `/media/usb/respaldos` |
| `PUERTO` | Puerto del servidor (`iniciar.bat` e `iniciar.sh`). Las páginas servidas por el sistema llaman al API en su mismo origen, así que funciona con cualquier puerto; el 8000 fijo de `config.js` solo se usa al abrir el HTML con doble clic (`file://`) o con un servidor estático externo. | `8000` | `8080` |
| `HOST` | Interfaz donde escucha el servidor (solo `iniciar.bat`; `iniciar.sh` usa `0.0.0.0`). Con `0.0.0.0` se puede entrar desde otros equipos de la red. | `127.0.0.1` | `0.0.0.0` |

### Seguridad

**Clave de sesión y código maestro.** No hay valores fijos en el código. Si `SECRET_KEY` o
`CODIGO_MAESTRO` no están definidas, el sistema las genera al azar en el primer arranque y las
guarda en dos archivos locales, con permisos solo para el dueño (0600) y excluidos de git:

| Archivo | Contenido | Qué pasa si se borra |
|---|---|---|
| `backend/.clave_sesion` | Clave para firmar los tokens (`secrets.token_urlsafe(48)`). | Se genera otra al arrancar y todas las sesiones abiertas se cierran (hay que volver a iniciar sesión). |
| `backend/.codigo_maestro` | Código maestro de recuperación (p. ej. `ABCD-EFGH-JKLM-NPQR`). | Se genera y se muestra otro al arrancar; el anterior deja de servir. |

El código maestro se muestra **una sola vez** en la consola del servidor, en un recuadro, la
primera vez que arranca el sistema: anótalo y guárdalo en un lugar seguro, porque quien lo
tenga puede cambiar la contraseña de cualquier cuenta (incluida la del Administrador). Si lo
pierdes, consúltalo en `backend/.codigo_maestro` desde el equipo del servidor, o bórralo y
reinicia para generar uno nuevo. Para usar valores propios, defínelos en `.env` (Windows) o en
el entorno. Los valores de ejemplo publicados en el repositorio (los de `.env.ejemplo` y el
antiguo código del README) se ignoran aunque se copien a `.env`. No copies estos archivos a
otros equipos ni los incluyas en capturas o entregas.

**Generar el `.zip` del proyecto (entregas, USB).** No hay un script de empaquetado. Genera el
`.zip` solo con los archivos del repositorio, que nunca incluyen `backend/.clave_sesion` ni
`backend/.codigo_maestro` (están en `.gitignore`), ni `.env`, la base `backend/esquina.db` o
`backend/backups/`:

- En GitHub: **Code → Download ZIP** (es el `la-esquina-del-cafe-main.zip` de la instalación), o
- desde la carpeta del proyecto, con Git (Windows, Linux o macOS):
  `git archive --format=zip --prefix=la-esquina-del-cafe/ -o la-esquina-del-cafe.zip HEAD`

**No comprimas la carpeta de trabajo con «Enviar a → Carpeta comprimida» ni con `zip -r`**:
incluiría la clave de sesión, el código maestro, `.env`, la base y los respaldos. Si no hay otra
opción, exclúyelos explícitamente, por ejemplo:
`zip -r la-esquina-del-cafe.zip . -x ".git/*" "venv/*" "*/__pycache__/*" ".env" "backend/.clave_sesion" "backend/.codigo_maestro" "backend/*.db" "backend/backups/*"`.
Si alguno de esos archivos llegó a salir del equipo, borra `backend/.clave_sesion` y
`backend/.codigo_maestro` y reinicia: se generan nuevos y los anteriores dejan de servir.

**Sesiones.** El token del login caduca a las `SESION_HORAS` horas. **Cerrar sesión**
(`POST /api/auth/logout`, que `menu.js` llama al pulsar «Cerrar sesión») invalida el token: si
alguien lo copió, deja de funcionar (401). Cambiar la contraseña de una cuenta (desde Usuarios o
con el código maestro) cierra todas las sesiones abiertas de esa cuenta. El mecanismo es un
contador por usuario (`usuario.version_sesion`): cerrar sesión en un equipo cierra también las
otras sesiones abiertas de esa misma cuenta.

**Intentos de inicio de sesión.** Tras **5 intentos fallidos en 15 minutos** para una misma cuenta
(su nombre de usuario y su correo cuentan juntos) el login responde «Demasiados intentos, espera
unos minutos.» aunque luego se escriba la contraseña correcta, hasta que pasen 15 minutos desde
el primero de esos intentos. Un login correcto o una recuperación con código maestro reinician el
conteo. El conteo vive en la memoria del servidor: reiniciarlo lo borra. El login nunca revela
qué falló (usuario inexistente, contraseña incorrecta o demasiado corta dan el mismo mensaje).
«Olvidé mi contraseña» tiene el mismo límite (5 intentos fallidos por cuenta en 15 minutos, 429
con el mismo mensaje) con un conteo **aparte**: bloquear la recuperación no bloquea el login ni
al revés. La **contraseña de Administrador en Mermas** (RF 11.1) también: 5 contraseñas
incorrectas en 15 minutos por el usuario que captura (conteo `merma:id:<id_usuario>`, aparte del
login) → 429 con el mismo mensaje, sin aplicar la merma, aunque luego se escriba la correcta; una
autorización correcta reinicia el conteo.

**Bitácora de seguridad.** Además de `SESION_INICIADA`: `SESION_FALLIDA` (cada intento fallido,
con el número de intento), `SESION_BLOQUEADA`, `SESION_CERRADA`, `RECUPERACION_CONTRASENA`,
`RECUPERACION_FALLIDA` (con el motivo y el número de intento), `RECUPERACION_BLOQUEADA`,
`AUTORIZACION_MERMA_FALLIDA` (qué merma y el número de intento; se guarda aunque la merma se
anule) y `AUTORIZACION_MERMA_BLOQUEADA`. Nunca se guardan la contraseña ni el código intentados. La
bitácora exige un usuario: si el intento es con un usuario que no existe, se anota en el primer
Administrador y el detalle dice «cuenta inexistente '…'».

---

## 9. Roles y permisos

Los permisos se validan en el backend con el token de la sesión (no basta con ocultar el
menú): un Cajero que llame a una ruta de Administrador recibe 403.

| Pantalla | Administrador | Cajero |
|---|:---:|:---:|
| Inicio (panel con métricas y alertas) | Sí | No |
| Caja (cobrar y corte de caja) | Sí | Sí (pantalla inicial del Cajero); cierra el corte de caja del día |
| Recepción de lotes | Sí | Sí |
| Mermas | Sí, ve el monto; si la pérdida supera $100 también necesita la contraseña de un Administrador | Sí; si la pérdida supera $100 necesita la contraseña de un Administrador y no ve el monto exacto |
| Inventario (semáforo) | Sí | No |
| Caducidades | Sí | No |
| Insumos y Productos (catálogos) | Sí | No |
| Ventas (historial, detalle, cancelación, devolución, consulta del corte) | Sí | No |
| Reportes PDF/CSV | Sí | No |
| Usuarios | Sí | No |
| Bitácora | Sí | No |
| Respaldos | Sí | No |

---

## 10. Estructura del proyecto

El backend sigue las 4 capas del Diseño v2.1 (Fig. 1): **Presentación** (`frontend/`) →
**API/Controladores** (`backend/routes/`, solo validan la entrada con Pydantic, aplican el rol
y llaman al servicio) → **Servicios** (`backend/services/`, reglas de negocio, PEPS,
explosión de recetas, alertas y bitácora, cada escritura en una transacción) → **Acceso a
datos** (`models.py` + SQLAlchemy + MySQL/SQLite). El frontend solo pinta lo que calcula el
backend (disponibilidad en Caja, nivel de alerta, si una merma requiere autorización).

```
la-esquina-del-cafe/
├── iniciar.bat              Arranque en Windows (MySQL local o SQLite), lee .env
├── iniciar.sh               Arranque en Linux/macOS/Codespaces (SQLite o MySQL en Docker)
├── requirements.txt         Dependencias de Python
├── .env.ejemplo             Plantilla de configuración (copiar como .env)
├── docs/
│   └── CORRECCIONES_MATRIZ_PRUEBAS.md  Respuesta a la matriz de pruebas del equipo evaluador
├── backend/
│   ├── main.py              App FastAPI: rutas, errores de negocio -> HTTP, migraciones al
│   │                        arrancar, frontend estático, respaldo diario y al cerrar
│   ├── database.py          Conexión SQLAlchemy (DATABASE_URL); MySQL en UTC; SQLite con BEGIN IMMEDIATE
│   ├── models.py            Modelos de las 14 tablas
│   ├── migraciones.py       Migraciones ligeras e idempotentes para bases ya existentes
│   ├── seed.py              Crea las tablas y carga los datos iniciales (única fuente de datos de prueba)
│   ├── preparar.py          Ayudante de iniciar.bat/.sh: dependencias, base de datos, migraciones,
│   │                        reiniciar la base de prueba (con respaldo previo), puerto, navegador
│   ├── database/
│   │   └── estructura.sql   Script SQL de referencia del esquema (MySQL), con triggers de la bitácora
│   ├── routes/              Capa de API/Controladores (mismas URLs /api/...)
│   │   ├── auth.py          /api/auth: login y recuperación de contraseña
│   │   ├── panel.py         /api/dashboard/resumen: panel principal
│   │   ├── inventario.py    /api/inventario/semaforo
│   │   ├── ventas.py        /api/ventas: productos, validar-comanda, cobro, historial, resumen,
│   │   │                    detalle, cancelación, devolución y corte de caja
│   │   ├── recepcion.py     /api/almacen/catalogos y /recepcion
│   │   ├── caducidades.py   /api/almacen/lotes y /caducidades/resumen
│   │   ├── mermas.py        /api/almacen/mermas y /mermas/previsualizar
│   │   ├── catalogos.py     /api/catalogos: insumos y productos con recetas
│   │   ├── usuarios.py      /api/admin/usuarios
│   │   ├── reportes.py      /api/admin/reportes (vista previa, PDF y CSV)
│   │   ├── bitacora.py      /api/admin/bitacora (solo lectura)
│   │   └── respaldos.py     /api/admin/respaldos
│   ├── services/            Capa de Servicios
│   │   ├── venta_service.py Cobro ACID con PEPS, validar-comanda, cancelación, devolución, corte de caja
│   │   ├── inventario_service.py  Existencia vigente unificada, recepción, lotes, nivel_alerta, mermas
│   │   ├── catalogo_service.py    Insumos y productos/recetas
│   │   ├── usuario_service.py     Usuarios, política de contraseñas, login y recuperación
│   │   ├── panel_service.py       Panel principal y semáforo
│   │   ├── reportes_service.py    Datos de los reportes y exportación
│   │   ├── reportes_export.py     Generación de PDF y CSV
│   │   ├── respaldos.py     Respaldos .sql, programador diario, unidad externa, retención
│   │   ├── revision_caducidades.py  Revisión de caducidades al iniciar y una vez al día (RF 6)
│   │   ├── bitacora.py      Registro y consulta de la bitácora
│   │   ├── errores.py       Errores de negocio (400/403/404/409) sin depender de HTTP
│   │   ├── estados.py       Estados de lote: Vigente / Agotado / Caducado
│   │   ├── contrasenas.py   Hash PBKDF2 y política de contraseñas
│   │   ├── sesion.py        Tokens JWT y control de acceso por rol
│   │   └── tiempo.py        Zona horaria del negocio (único lugar donde se define)
│   ├── pruebas/             Pruebas automáticas y correr_todas.py (ver sección 11)
│   └── backups/             Respaldos .sql generados (no se sube a Git)
└── frontend/
    ├── login.html, inicio.html, caja.html, ...   Una página por pantalla
    ├── css/estilos.css      Estilos de todo el sistema
    └── js/
        ├── config.js        Dirección del API, sesión, token en cada petición y mensajes de error (cargar primero)
        ├── menu.js          Barra superior, menú lateral por rol, diálogo Sí/No único y avisos (toast)
        └── <pantalla>.js    Lógica de cada pantalla
```

---

## 11. Pruebas

Las pruebas son scripts en `backend/pruebas/`. Cada una crea una base SQLite temporal, así
que no tocan tus datos; cada comprobación se imprime como `OK` o `FALLA` y el script termina
con código 0 si todo pasa.

**Correr todas** (desde la carpeta del proyecto):

```bash
python3 backend/pruebas/correr_todas.py          # Linux/macOS/Codespaces
venv\Scripts\python backend\pruebas\correr_todas.py   # Windows
```

`correr_todas.py` ejecuta cada `prueba_*.py` en su propio proceso, muestra las comprobaciones
que fallaron y un resumen final, y termina con código distinto de 0 si alguna falla. Opciones:
`-v` muestra la salida completa; `correr_todas.py caja lote` corre solo las pruebas cuyo nombre
contiene esas palabras. Ignora `DATABASE_URL` para no tocar la base real (usa
`--con-database-url` solo con una base MySQL vacía creada para pruebas).

Una sola prueba: `cd backend` y `python3 pruebas/prueba_reportes.py`. Las partes del frontend
se prueban con Node si está instalado (si no, esas comprobaciones se omiten).

| Archivo | Qué prueba |
|---|---|
| `prueba_bitacora_inmutable.py` | La bitácora rechaza UPDATE/DELETE en la base (triggers) e INSERT sigue funcionando (RF 13). |
| `prueba_cache_estaticos.py` | `.js` y `.css` con `Cache-Control: no-cache` + ETag (304 si no cambiaron, versión nueva si se actualizaron); `.html` con `no-store`. |
| `prueba_caja_sin_backend.py` | Caja sin catálogo simulado: sin backend avisa y no permite cobrar. |
| `prueba_caja_stock_factura.py` | Límite de la comanda según el stock compartido (validar-comanda, RF 7; RI 2). |
| `prueba_capas.py` | Separación por capas: controladores sin acceso directo a la BD, servicios sin FastAPI, mismas URLs, merma previsualizada sin costo para el Cajero, nivel_alerta del backend. |
| `prueba_caducidades_programadas.py` | Al iniciar el sistema los lotes vencidos pasan a Caducado sin abrir ninguna pantalla; el que caduca hoy sigue Vigente; al cambiar el día se revisa otra vez (una vez por día); bitácora con cuántos caducaron solo si fueron > 0; el hilo se detiene al cerrar (RF 6). |
| `prueba_caducidad_recepcion.py` | La columna Caducidad de la tabla de lotes de Recepción muestra «No perecedero» (nunca «null») para insumos no perecederos. |
| `prueba_catalogos_estado.py` | Editar, desactivar/activar y eliminar insumos y productos. |
| `prueba_categorias_caja.py` | Pestañas de Caja generadas con las categorías de los productos activos (Panadería y Repostería aparecen y se venden); nombres escapados. |
| `prueba_clave_sesion.py` | Sin `SECRET_KEY` se genera una clave aleatoria en `backend/.clave_sesion` (0600) y se reutiliza; un token firmado con la clave fija antigua → 401. |
| `prueba_cobro_rapido.py` | Venta de un producto en 3 toques con pago exacto, tarjeta o billete; sin `alert()`; Enter y doble toque (RNF 3). |
| `prueba_codigo_maestro.py` | Sin `CODIGO_MAESTRO` se genera uno aleatorio, se muestra una sola vez y se reutiliza; el código antiguo publicado ya no sirve; cada recuperación (exitosa o fallida) queda en bitácora. |
| `prueba_confirmaciones.py` | Diálogo Sí/No único en eliminar, cancelar, devolver y desactivar; "Desactivar" cuando no se puede eliminar (RF 14). |
| `prueba_contrasenas.py` | Contraseña solo con letras y números, mínimo 8, en alta, edición y recuperación (RNF 1). |
| `prueba_corte_bloquea_cobro.py` | Con el corte del día cerrado, el cobro se bloquea (409 «El corte de hoy ya se cerró», sin venta ni descuento); Caja deshabilita Cobrar y muestra el aviso; el corte de ayer no afecta hoy. |
| `prueba_costo_lote.py` | Convención única del costo de lote: por unidad de compra (factura), costo base = costo ÷ factor en mermas, PEPS y reportes; leche $22/L, merma de 5 L = $110 pide autorización; `DECIMAL(12,4)`. |
| `prueba_devolucion_parcial.py` | Devolución de productos específicos (con lote caducado a merma), cancelación posterior, tarjetas del historial y corte de caja por el Cajero (RF 9). |
| `prueba_historial_dia_completo.py` | Día con 130 tickets: con `?fecha=` la lista trae todas las ventas y las tarjetas suman el día completo (incluidas una cancelación y una devolución en ventas viejas), igual que el corte de caja y el reporte de ventas; sin fecha siguen las últimas 100; la tabla pagina con «Mostrar más». |
| `prueba_dialogos_insumos.py` | Insumo usado en productos activos: Eliminar y Desactivar solo informan y listan los productos (sin ofrecer Desactivar); «Esta acción no se puede deshacer» solo en acciones irreversibles (diálogo real de `menu.js`). |
| `prueba_estados_venta.py` | Etiquetas de los estados en Ventas (lista y detalle): Finalizada, Con devolución, Con devolución (total), Cancelada, con los mismos valores en `venta.estado`; columna «Ventas finalizadas» en la vista previa, PDF y CSV; ningún texto visible dice «Completada» (RF 7 CA2, RF 9 CA3). |
| `prueba_errores_sesion.py` | Mensajes de error y cierre de sesión. |
| `prueba_factor_conversion.py` | kg↔g y L↔ml exigen factor 1000 al dar de alta y al editar (400 «1 kg = 1000 g; el factor debe ser 1000.»); la edición también rechaza unidades de compra fuera del catálogo («bulto»); 2 kg = 2000 g y el costo por g cuadra; seed sin factores distintos de 1000; `insumos.js` deja el factor en 1000 de solo lectura (RF 2, RF 4 CA2). |
| `prueba_fecha_recepcion.py` | Recepción muestra «Fecha de recepción» como texto no editable con la hora del negocio (se actualiza cada 30 s), no la manda al backend; el backend ignora cualquier fecha enviada y guarda la del reloj; columna «Fecha de recepción» en la tabla de lotes (RF 4.1 CA1). |
| `prueba_intentos_login.py` | 5 intentos fallidos por cuenta en 15 min → 429 «Demasiados intentos, espera unos minutos.»; vence a los 15 min; bitácora `SESION_FALLIDA` / `SESION_BLOQUEADA`. |
| `prueba_intentos_recuperacion.py` | «Olvidé mi contraseña»: 5 fallos por cuenta en 15 min → 429 y `RECUPERACION_BLOQUEADA`; conteo independiente del login; vence a los 15 min. |
| `prueba_inventario_vigente.py` | Inventario, Caducidades, Panel y Caja muestran la misma existencia vigente tras cada movimiento; semáforo en tiempo real (RF 8, 10). |
| `prueba_limites.py` | Máximos de monto recibido, cantidades de recepción, precio, costo, factor, mínimo, receta, cantidad y total de venta, efectivo del corte y costos calculados (400 legible, NaN/Infinity incluidos, nunca 500; corrida también contra MySQL estricto). |
| `prueba_login_contrasena_corta.py` | Contraseña corta en el login = contraseña incorrecta, sin mencionar la regla de 8 caracteres (CP-INT-05). |
| `prueba_logout.py` | Tras `POST /api/auth/logout` el token anterior → 401 (CP-FUN-20); cambiar la contraseña cierra las sesiones anteriores; `menu.js` llama al logout. |
| `prueba_lote.py` | Campo Lote en Recepción: obligatorio, formato, único por insumo y visible en todas las pantallas y reportes (RF 4). |
| `prueba_merma_autorizacion_admin.py` | Merma > $100 pide la contraseña de un Administrador activo a Cajero **y** Administrador (RF 11.1, SRS v1.2): $100.00 exactos no la piden, contraseña correcta aplica, incorrecta / de Admin desactivado / del Cajero anula sin tocar el inventario; RI 4 (monto solo al Admin); textos de `mermas.html`/`mermas.js`. |
| `prueba_merma_intentos.py` | Contraseña de Administrador en Mermas: 5 incorrectas en 15 min por usuario → 429 «Demasiados intentos…» sin aplicar la merma (ni con la correcta); bitácora `AUTORIZACION_MERMA_FALLIDA` (sin la contraseña) / `AUTORIZACION_MERMA_BLOQUEADA`; conteo aparte del login y por usuario; la autorización correcta lo reinicia; `mermas.js` muestra el aviso en el modal (RF 11.1). |
| `prueba_merma_sin_costo_cajero.py` | `POST /api/almacen/mermas` no devuelve el costo al Cajero (RI 4); el Administrador sí lo recibe; ninguna respuesta del Cajero trae claves de costo. |
| `prueba_migraciones.py` | Migraciones sobre una base con el esquema anterior: idempotentes y el sistema funciona después. |
| `prueba_montos_centavos.py` | Campos de dinero con centavos: precio de venta `step="0.01" min="0.01"` (como el backend), efectivo recibido y efectivo contado del corte (Caja y Ventas) `step="0.01"`; ningún campo numérico con `step="0.50"`; el backend acepta $45.90 / $39.99 y cobra con $50.30. |
| `prueba_nombres_duplicados.py` | Productos e insumos rechazan nombres repetidos sin distinguir mayúsculas, acentos en mayúscula ni espacios; al editar, el propio nombre no cuenta. |
| `prueba_nota_recepcion.py` | Nota de recepción opcional (antes factura `FAC-####`): texto libre de hasta 30 caracteres que puede repetirse, también para el mismo insumo (dos lotes de la misma factura con distinta caducidad); el código de lote sigue siendo único por insumo (409); ayuda bajo el campo Lote (RF 4). |
| `prueba_panel_caducar.py` | «Próximos a caducar» del Panel = «por vencer» de Caducidades (3 por vencer + 2 caducados → 3, no 5); los caducados se cuentan aparte y siguen en la tabla de alertas. |
| `prueba_panel_acciones.py` | Botones de acciones del panel principal y badges. |
| `prueba_puerto_api.py` | `config.js` usa el mismo origen cuando la página la sirve FastAPI (marca `/servidor-api.js`), con cualquier `PUERTO`; el 8000 fijo solo para `file://` y servidores estáticos externos. |
| `prueba_reabrir_corte.py` | «Reabrir corte» solo para el Administrador (403 al Cajero), con confirmación Sí/No y bitácora; Caja vuelve a cobrar y el siguiente cierre recalcula con todas las ventas del día. |
| `prueba_recepcion_validaciones.py` | Recepción rechaza costo negativo y proveedor inexistente (400, sin crear lote); costo 0 y sin proveedor sí se aceptan. |
| `prueba_reiniciar.py` | `preparar.py reiniciar` sobre una base con datos viejos: pide SI, respaldo previo, seed nuevo (Panqué y sus 4 insumos, sin insumos duplicados) y no borra respaldos existentes. |
| `prueba_reportes.py` | Reportes PDF y CSV de ventas, consumo y mermas (RF 12). |
| `prueba_respaldos.py` | Respaldo diario programado, recuperación del diario perdido (al arrancar y al día siguiente antes de la hora), sin duplicados, unidad externa, retención de 30 días, folio, endpoint de estado, hora y unidad externa elegidas en la pantalla (archivo local, prioridad, validación HH:MM, bitácora) y respaldo al cerrar sin duplicarse (manejador de consola de Windows + shutdown) (RF 15). |
| `prueba_respaldos_texto.py` | La pantalla de Respaldos no usa términos técnicos (.SQL, tablas). |
| `prueba_semaforo_minimo_cero.py` | Umbral mínimo 0: con existencias → verde, sin existencias → rojo, sin porcentaje («Sin mínimo» en `semaforo.js`); rojo en el Semáforo ⇔ stock bajo en el Panel (RI 3, RF 10). |
| `prueba_semaforo_umbrales.py` | Semáforo con el porcentaje sin redondear: 2500/2499 → amarillo, 120 % exacto → amarillo, 2500/2079 (120.25 %) → verde; mínimo 0 según SRS v1.2. |
| `prueba_seed.py` | Datos iniciales: un insumo por concepto, Panqué de mantequilla, recetas coherentes y ventas reales. |
| `prueba_stock_insuficiente.py` | Cobro con stock insuficiente -> 409 sin efectos; cobros simultáneos sin vender de más (SQLite y MySQL); "Ajustar comanda" (RF 7). |
| `prueba_terminologia.py` | Ningún texto visible del frontend (texto y atributos visibles de los `.html`, cadenas de los `.js`) ni mensaje del backend usa tabla, campo, consulta/consultar, llave, índice o «base de datos», con cualquier mayúscula o acento (ids, clases y mensajes del log del servidor no cuentan); en el Semáforo no aparece «producto(s)» (RNF 4). |
| `prueba_unidad_base_insumo.py` | La unidad base de un insumo con lotes, recetas o movimientos no se puede cambiar (409 que sugiere crear un insumo nuevo); selector deshabilitado en `insumos.js`. |
| `prueba_unidades_recepcion.py` | Recepción solo acepta la unidad base, su múltiplo (kg↔g, L↔ml) o la unidad de compra del catálogo; 2 cja de "Vasos 12 oz" = 100 pza, leche con kg → 400; selector de recepcion.js con las unidades del insumo. |
| `prueba_unidades_selectores.py` | Unidad base visible en los selectores de insumo de recetas, recepción y mermas. |
| `prueba_usuarios_admin.py` | Un Administrador no puede desactivarse ni quitarse el rol y nunca quedan 0 Administradores activos (400); `usuarios.js` lo bloquea; flujo del formulario: contraseña con símbolo → mensaje, sin símbolo → guarda. |
| `prueba_usuarios_correo.py` | Correo de usuario opcional y único si se captura. |
| `prueba_usuarios_nombre_rol.py` | Nombre de usuario sin «@» (no igual al correo de otra cuenta), correo distinto del nombre de usuario de otra cuenta y rol solo Administrador o Cajero (400/409); mismas reglas en `usuarios.js`. |
| `prueba_xss_semaforo.py` | `semaforo.js` escapa nombre, categoría, código, unidad y etiquetas (tarjetas, filtros y modal); un insumo `<img src=x onerror=...>` no genera etiquetas ni atributos. |
| `prueba_zona_horaria.py` | Una venta a las 23:30 hora de México cuenta en ese día aunque en UTC ya sea el siguiente. |

### Límites de los valores capturados

Para que ningún número desborde su columna `DECIMAL` en MySQL (que en modo estricto lo rechaza
con error), `backend/services/limites.py` concentra los máximos y se validan antes de guardar,
con un mensaje legible (400): precio $100,000.00; costo por unidad de compra $1,000,000.00;
cantidad de un lote 10,000,000 en unidad base; monto recibido $100,000.00; total de una venta
$1,000,000.00; 999 piezas por producto en una venta; factor de conversión de 0.0001 a 100,000;
mínimo 10,000,000; efectivo contado del corte $10,000,000.00. Si aun así la base rechaza un
valor, el sistema responde 400 y no 500.

### Migraciones de bases existentes

`create_all` crea las tablas que faltan, pero no agrega columnas, índices ni triggers a una
base que ya existe. Por eso `backend/migraciones.py` revisa la base con `inspect()` y aplica,
de forma idempotente y con la versión de cada motor (MySQL 8 y SQLite), lo que le falte:
estados de lote `Disponible` → `Vigente`, columna `codigo_lote` (NOT NULL e índice único por
insumo), triggers de la bitácora, columnas de devolución y del corte de caja, y correo
opcional (en SQLite se reconstruye la tabla `usuario` conservando los ids).

Se aplica sola al arrancar el servidor (`main.py`), en `iniciar.bat` (`preparar.py bd`) y en
`seed.py`. Verás en la consola líneas `Migración aplicada: ...` la primera vez; después ya no
cambia nada. **Antes de actualizar una base con datos reales, haz un respaldo** (pantalla
Respaldos o copia de `backend/esquina.db`). Si el usuario de MySQL no tiene permiso `TRIGGER`,
el sistema arranca igual y muestra un aviso (ver "Usuario de MySQL dedicado").

### Estados de lote

| Estado | Significado | Cuenta en la existencia vigente |
|---|---|:---:|
| `Vigente` | Tiene saldo y no ha vencido | Sí |
| `Agotado` | Su saldo llegó a 0 (RF 5); si una cancelación o devolución le regresa insumos, vuelve a `Vigente` | No |
| `Caducado` | Venció (o se marcó caducado): queda bloqueado para ventas y se canaliza a merma (RF 6) | No |

La existencia vigente (Inventario, Caja, Panel y Caducidades) se calcula en un solo lugar:
`services/inventario_service.py` → `existencias_vigentes()`.

---

## 12. Respaldos

**Dónde se guardan:** `backend/backups/` con nombres como
`respaldo_diario_20261122_230000.sql` (tipo, fecha y hora del negocio). Si
`RUTA_RESPALDO_EXTERNO` apunta a una carpeta existente, cada respaldo también se copia ahí.
En ambas carpetas se borran solos los respaldos de más de 30 días.

**Cuándo se generan (RF 15):**

- **Diario**, a la hora programada (23:00 por omisión). Cada minuto, y al arrancar, el sistema
  calcula el último horario programado que ya pasó (hoy a esa hora si ya pasó; si no, ayer a esa
  hora) y, si no hay un respaldo diario hecho desde ese momento, lo genera. Así se recupera el
  diario perdido aunque la computadora haya estado apagada a la hora programada, incluso si se
  enciende al día siguiente antes de la hora (después, a la hora de ese día, se hace el de hoy).
  No se duplica: un candado de hilo + un candado de archivo (`backups/.respaldo_diario.lock`)
  evitan que dos procesos lo generen a la vez. En una instalación nueva, sin ningún diario, el
  primero se hace al arrancar.
- **Al cerrar el sistema**: con Ctrl+C (evento shutdown) y, en Windows, también al cerrar la
  ventana de la consola con la X, cerrar sesión o apagar el equipo (`SetConsoleCtrlHandler` con
  `ctypes`, sin dependencias nuevas; la copia se hace en los ~5 s que da Windows). Se genera una
  sola vez por arranque: si ya la hizo el cierre de la ventana, el shutdown no la repite. En
  Linux/Codespaces solo aplica Ctrl+C.
- **Manual**, con el botón "Hacer copia de seguridad ahora" en la pantalla Respaldos.

**Hora programada y unidad externa desde la pantalla.** En Respaldos > *Programación de copias*
el Administrador elige la hora del diario (`HH:MM`) y la carpeta de la unidad externa; cada cambio
pide confirmación y queda en la bitácora (`RESPALDO_HORA_CAMBIADA`, `RESPALDO_RUTA_EXTERNA`). Se
guardan en el archivo local `backend/.config_respaldos.json` (no se sube a git; no se usa la base
de datos), que se lee en cada uso, así que no hace falta reiniciar. Prioridad: lo guardado en la
pantalla > `HORA_RESPALDO` / `RUTA_RESPALDO_EXTERNO` > 23:00 / sin unidad. Si la carpeta no existe
(USB desconectada), se guarda igual y la pantalla avisa que la unidad no está disponible: las
copias quedan solo en local hasta que se conecte (CA2). Dejar la carpeta vacía en la pantalla
desactiva la unidad externa aunque exista `RUTA_RESPALDO_EXTERNO`.
API: `PUT /api/admin/respaldos/hora` (`{"hora": "08:30"}`) y
`PUT /api/admin/respaldos/unidad-externa` (`{"ruta": "E:\\RespaldosCafe"}`), solo Administrador.

La pantalla Respaldos muestra la hora programada, el próximo respaldo (o "pendiente" si se
perdió el último), el último diario, el estado de la unidad externa y el historial con folio
fijo (`BKP-20261122-230000-D`), tipo, ubicación y descarga del `.sql`.

**Restaurar un respaldo en MySQL.** El archivo trae la estructura (`DROP TABLE` + `CREATE TABLE`)
y los datos de las 14 tablas, pero no crea la base. Primero apaga el sistema (Ctrl+C), luego:

```bat
:: 1. Crear la base si no existe (si existe, sus tablas se reemplazan)
mysql -u root -p -e "CREATE DATABASE IF NOT EXISTS la_esquina_del_cafe CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"

:: 2. Cargar el respaldo (en cmd; en PowerShell usa: cmd /c "mysql -u root -p la_esquina_del_cafe < archivo.sql")
mysql -u root -p la_esquina_del_cafe < backend\backups\respaldo_diario_20261122_230000.sql
```

Si `mysql` no se reconoce como comando, usa la ruta completa
(`"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe"`) o, en MySQL Workbench,
**Server > Data Import > Import from Self-Contained File**, elige el `.sql` y la base
`la_esquina_del_cafe` como destino. Con el MySQL de Docker:
`docker exec -i mysql-cafe mysql -uroot -pcafe1234 la_esquina_del_cafe < archivo.sql`.

Los respaldos hechos con SQLite usan otra sintaxis: se restauran en un archivo SQLite nuevo
(`sqlite3 esquina.db < archivo.sql`), no en MySQL.

---

## 13. Solución de problemas comunes

**"Address already in use" / "El puerto 8000 ya está en uso"**
Ya hay otro servidor abierto (otra ventana de `iniciar.bat`/`iniciar.sh`). Ciérralo con Ctrl+C
o usa otro puerto (`PUERTO=8001` en `.env`, o `PUERTO=8001 ./iniciar.sh`). Para ver qué programa
lo ocupa: `netstat -ano | findstr :8000` (Windows) o `lsof -i :8000` (Linux/macOS).

**"No se reconoce `iniciar.bat`" o "No such file" al arrancar desde el `.zip`**
Revisa que la terminal esté en la carpeta que contiene `iniciar.bat`. Al extraer, Windows a
veces crea una carpeta dentro de otra (`la-esquina-del-cafe-main\la-esquina-del-cafe-main`);
entra a la de adentro.

**"Python was not found" o "python no se reconoce como comando"**
Python no está en el PATH. Usa `py` en lugar de `python` (`py -m venv venv`), o reinstala
Python marcando **"Add python.exe to PATH"**. En PowerShell, si usas la ruta completa de
Python, ponle `&` adelante: `& "C:\ruta\a\python.exe" -m venv venv`. Corre los comandos
siempre **dentro de la carpeta del proyecto** (la que contiene `requirements.txt`); si no,
aparece "Could not open requirements file".

**Después de actualizar, una pantalla se comporta como antes**
El servidor ya obliga al navegador a revalidar los `.js` y `.css` en cada carga
(`Cache-Control: no-cache`) y no guarda las páginas `.html` (`no-store`). Si aun así ves algo
viejo, es que el navegador lo guardó con una versión anterior del sistema: recarga una vez con
Ctrl+F5 (Cmd+Shift+R en macOS).

**"MySQL no responde"**
- Windows: abre *Servicios*, busca `MySQL80` y dale *Iniciar* (o `net start MySQL80` en una
  terminal de administrador).
- Revisa host, puerto, usuario y contraseña de `DATABASE_URL` en `.env`. Si el mensaje dice
  "usuario o contraseña incorrectos", la contraseña no coincide con la de MySQL. Si tu
  contraseña tiene `@`, `:`, `/`, `#` o `%`, escríbela codificada (`@` = `%40`, etc.).
- Con Docker: `docker start mysql-cafe` y `docker logs mysql-cafe`.
- Mientras tanto puedes trabajar con `iniciar.bat sqlite` o `./iniciar.sh`.

**Falta una dependencia (`ModuleNotFoundError: No module named ...`)**
Instala las dependencias con el mismo Python que arranca el sistema:
`venv\Scripts\python -m pip install -r requirements.txt` (Windows) o
`venv/bin/python -m pip install -r requirements.txt` (Linux/macOS). `iniciar.bat` te dice el
comando exacto.

**"Usuario o contraseña incorrectos" con el usuario "admin"**
No existe un usuario `admin`. Entra con `admin@esquinadelcafe.mx` / `admin123` (o el nombre
`Andres Mosso`). Si la base está vacía o ya cambiaron la contraseña, usa "¿Olvidaste tu
contraseña?" con el código maestro, o repuebla la base con `iniciar.bat reset` (borra los datos).

**El navegador muestra la versión vieja de una pantalla**
Recarga sin caché con **Ctrl+Shift+R** (Cmd+Shift+R en Mac). Las páginas `.html` no se guardan
en caché, pero los `.js` y `.css` sí.

**"Unidad externa no disponible" en Respaldos**
La carpeta configurada (en la pantalla Respaldos o en `RUTA_RESPALDO_EXTERNO`) no existe o la
USB no está conectada (o cambió de letra, por ejemplo de `E:` a `F:`). Conecta la unidad y crea
la carpeta (`mkdir E:\RespaldosCafe`), o corrige la ruta en la pantalla Respaldos (no hace falta
reiniciar). Mientras tanto los respaldos se siguen guardando en `backend/backups/`. Si la cambias
en `.env`, reinicia el sistema.

---

## 14. Flujo de trabajo con Git

1. Actualiza `main` y crea una rama para cada cambio, con un nombre que lo describa:

   ```bash
   git checkout main
   git pull
   git checkout -b fix-caja-stock      # ej.: rf21-respaldos, mejora-reportes-pdf
   ```

2. Haz commits pequeños con mensajes en español que digan qué cambió y por qué.
3. Antes de subir, corre las pruebas de `backend/pruebas/`.
4. Sube la rama y abre un Pull Request hacia `main` en GitHub:

   ```bash
   git push -u origin fix-caja-stock
   ```

5. Otro integrante revisa el PR; cuando esté aprobado se hace merge a `main`. Nadie sube
   cambios directamente a `main`.

**No subir a Git** (ya están en `.gitignore`):

- `.env`: tiene contraseñas y claves. Sube solo `.env.ejemplo`.
- `venv/`, `__pycache__/`, `*.pyc`.
- Bases de datos `*.db` (SQLite).
- `backend/backups/`: los respaldos contienen todos los datos del negocio.
- `backend/.config_respaldos.json`: hora y unidad externa de los respaldos de esta instalación.
- `.vscode/` y otras configuraciones personales del editor.
