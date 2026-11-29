const API_USUARIOS = `${API_BASE}/api/admin/usuarios`;
let listaUsuarios = [];

const PATRON_CORREO = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

function mostrarMensajeUsuarios(texto, esError = false) {
  const msg = document.getElementById("msg-usuarios");
  msg.className = esError ? "alerta-error" : "badge-verde";
  msg.style.display = "block";
  msg.style.padding = "12px 16px";
  msg.style.borderRadius = "10px";
  msg.textContent = texto;
}

// RF 1: un Administrador no puede desactivarse ni quitarse el rol, y siempre debe quedar al
// menos un Administrador activo. Mismas reglas que el backend (que es quien manda).
const MSG_PROPIA_DESACTIVAR = "No puedes desactivar tu propia cuenta. Pide a otro Administrador que lo haga.";
const MSG_PROPIO_ROL = "No puedes quitarte el rol de Administrador. Pide a otro Administrador que lo haga.";

function esMiCuenta(u) {
  const yo = obtenerUsuario();
  return Boolean(u && yo && String(u.id_usuario) === String(yo.id_usuario));
}

function esAdminActivo(u) {
  return u.rol === "Administrador" && u.estado === "Activo";
}

function esUnicoAdminActivo(u) {
  return esAdminActivo(u) && listaUsuarios.filter(esAdminActivo).length === 1;
}

// ¿Por qué no se puede dejar esta cuenta con ese rol/estado? null si se puede
function motivoBloqueoAdmin(u, rol, estado) {
  if (!u) return null;
  if (esMiCuenta(u) && estado !== "Activo") return MSG_PROPIA_DESACTIVAR;
  if (esMiCuenta(u) && rol !== "Administrador") return MSG_PROPIO_ROL;
  if (esUnicoAdminActivo(u) && !(rol === "Administrador" && estado === "Activo")) {
    return `«${u.nombre_usuario}» es el único Administrador activo: debe quedar al menos uno.`;
  }
  return null;
}

// Mismas reglas que el backend (RF 1.1); devuelve el primer problema o null
function validarFormularioUsuario(payload, idEditando) {
  if (!payload.nombre_usuario) return "El nombre de usuario es obligatorio.";
  const anterior = idEditando ? listaUsuarios.find(u => String(u.id_usuario) === String(idEditando)) : null;
  if (payload.nombre_usuario.includes("@") && (!anterior || anterior.nombre_usuario !== payload.nombre_usuario)) {
    return "El nombre de usuario no puede contener «@»: se confundiría con un correo al iniciar sesión.";
  }
  if (!["Administrador", "Cajero"].includes(payload.rol)) return "El rol debe ser Administrador o Cajero.";
  // El correo es opcional; si se captura, debe tener formato válido y no repetirse
  if (payload.correo && !PATRON_CORREO.test(payload.correo)) return "El correo electrónico no es válido. Ejemplo: nombre@dominio.com";

  const pass = payload.contrasena;
  if (!idEditando && !pass) return "La contraseña es obligatoria.";
  if (pass && !cumplePoliticaContrasena(pass)) return MENSAJE_POLITICA_CONTRASENA;

  const original = idEditando ? listaUsuarios.find(u => String(u.id_usuario) === String(idEditando)) : null;
  const bloqueo = motivoBloqueoAdmin(original, payload.rol, payload.estado);
  if (bloqueo) return bloqueo;

  const otro = listaUsuarios.filter(u => String(u.id_usuario) !== String(idEditando || ""));
  if (otro.some(u => u.nombre_usuario.toLowerCase() === payload.nombre_usuario.toLowerCase())) {
    return `El nombre de usuario «${payload.nombre_usuario}» ya está en uso. Elige otro.`;
  }
  if (payload.correo && otro.some(u => (u.correo || "").toLowerCase() === payload.correo.toLowerCase())) {
    return `El correo ${payload.correo.toLowerCase()} ya está registrado en otra cuenta.`;
  }
  return null;
}

function abrirNuevoUsuario() {
  document.getElementById("titulo-modal-usr").textContent = "Nuevo usuario";
  document.getElementById("usr-id").value = "";
  document.getElementById("form-usuario").reset();
  document.getElementById("usr-pass").required = true;
  document.getElementById("lbl-usr-pass").textContent = "Contraseña (mín. 8, solo letras y números)";
  document.getElementById("grupo-usr-estado").style.display = "none";
  document.getElementById("usr-rol").disabled = false;
  document.getElementById("usr-estado").disabled = false;
  document.getElementById("usr-aviso-propia").style.display = "none";
  document.getElementById("error-modal-usr").style.display = "none";
  abrirModal("modal-usuario");
}

function abrirEditarUsuario(id) {
  const u = listaUsuarios.find(x => x.id_usuario === id);
  if (!u) return;

  document.getElementById("titulo-modal-usr").textContent = "Editar usuario";
  document.getElementById("usr-id").value = u.id_usuario;
  document.getElementById("usr-nombre").value = u.nombre_usuario;
  document.getElementById("usr-correo").value = u.correo || "";
  document.getElementById("usr-rol").value = u.rol;
  document.getElementById("usr-estado").value = u.estado;
  document.getElementById("usr-pass").value = "";
  document.getElementById("usr-pass").required = false;
  document.getElementById("lbl-usr-pass").textContent = "Nueva contraseña (dejar vacío para conservar actual)";
  document.getElementById("grupo-usr-estado").style.display = "";
  // Tu propia cuenta: el rol y el estado quedan fijos (el backend también lo rechaza)
  const propia = esMiCuenta(u);
  document.getElementById("usr-rol").disabled = propia;
  document.getElementById("usr-estado").disabled = propia;
  document.getElementById("usr-aviso-propia").style.display = propia ? "" : "none";
  document.getElementById("error-modal-usr").style.display = "none";
  abrirModal("modal-usuario");
}

function alternarEstadoUsuario(id) {
  const u = listaUsuarios.find(x => x.id_usuario === id);
  if (!u) return;
  const nuevoEstado = u.estado === "Activo" ? "Inactivo" : "Activo";
  const bloqueo = motivoBloqueoAdmin(u, u.rol, nuevoEstado);
  if (bloqueo) {
    mostrarMensajeUsuarios(bloqueo, true);
    return;
  }

  mostrarConfirmacion({
    titulo: `${nuevoEstado === "Inactivo" ? "Desactivar" : "Reactivar"} cuenta`,
    mensaje: `¿Seguro que deseas cambiar el estado de "${u.nombre_usuario}" a ${nuevoEstado}?`,
    textoConfirmar: nuevoEstado === "Inactivo" ? "Sí, desactivar" : "Sí, activar",
    nota: nuevoEstado === "Inactivo" ? "Ya no podrá iniciar sesión; puedes volver a activarla después." : "",
    onConfirmar: async () => {
      const admin = obtenerUsuario();
      const resp = await fetch(`${API_USUARIOS}/${id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          nombre_usuario: u.nombre_usuario,
          correo: u.correo,
          rol: u.rol,
          estado: nuevoEstado,
          id_admin: admin.id_usuario || 1,
        }),
      });
      if (!resp.ok) {
        mostrarMensajeUsuarios(mensajeError(await leerJsonSeguro(resp), "No se pudo cambiar el estado de la cuenta.", resp.status), true);
        return;
      }
      await cargarUsuarios();
    },
  });
}

// Desactivar deshabilitado (con el motivo en el tooltip) para tu cuenta y el único Administrador
function botonEstadoUsuario(u) {
  if (u.estado !== "Activo") {
    return `<button type="button" class="btn btn-secundario" onclick="alternarEstadoUsuario(${u.id_usuario})">Activar</button>`;
  }
  const bloqueo = motivoBloqueoAdmin(u, u.rol, "Inactivo");
  if (bloqueo) {
    const motivo = escaparHtml(bloqueo);
    return `<span class="btn-con-motivo" title="${motivo}"><button type="button" class="btn btn-peligro" disabled title="${motivo}">Desactivar</button></span>`;
  }
  return `<button type="button" class="btn btn-peligro" onclick="alternarEstadoUsuario(${u.id_usuario})">Desactivar</button>`;
}

async function cargarUsuarios() {
  let data;
  try {
    const resp = await fetch(API_USUARIOS);
    data = await leerJsonSeguro(resp);
    if (!resp.ok) throw new Error(mensajeError(data, "No se pudo cargar la lista de usuarios.", resp.status));
  } catch (err) {
    mostrarMensajeUsuarios(mensajeExcepcion(err, "No se pudo cargar la lista de usuarios."), true);
    return;
  }
  listaUsuarios = data.usuarios || [];

  document.getElementById("tabla-usuarios").innerHTML = listaUsuarios.map(u => `
    <tr>
      <td><strong>${escaparHtml(u.nombre_usuario)}</strong>${esMiCuenta(u) ? ' <small class="texto-tenue">(tu cuenta)</small>' : ""}</td>
      <td>${u.correo ? escaparHtml(u.correo) : "—"}</td>
      <td>${escaparHtml(u.rol)}</td>
      <td>${u.estado === "Activo" ? '<span class="badge badge-verde">Activo</span>' : '<span class="badge badge-rojo">Inactivo</span>'}</td>
      <td>${escaparHtml(u.fecha_registro)}</td>
      <td><div class="acciones-botones">
        <button type="button" class="btn btn-secundario" onclick="abrirEditarUsuario(${u.id_usuario})">Editar</button>
        ${botonEstadoUsuario(u)}
      </div></td>
    </tr>
  `).join("");
}

document.addEventListener("DOMContentLoaded", async () => {
  await cargarUsuarios();
  document.getElementById("btn-nuevo-usuario").addEventListener("click", abrirNuevoUsuario);

  // Validación propia con mensajes en español (en lugar de la burbuja del navegador)
  document.getElementById("form-usuario").noValidate = true;

  document.getElementById("form-usuario").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = document.getElementById("error-modal-usr");
    errBox.style.display = "none";

    const id = document.getElementById("usr-id").value;
    const admin = obtenerUsuario();
    const payload = {
      nombre_usuario: document.getElementById("usr-nombre").value.trim(),
      correo: document.getElementById("usr-correo").value.trim(),
      rol: document.getElementById("usr-rol").value,   // deshabilitado en tu cuenta: conserva Administrador
      contrasena: document.getElementById("usr-pass").value,
      estado: document.getElementById("usr-estado").value || "Activo",
      id_admin: admin.id_usuario || 1,
    };

    const problema = validarFormularioUsuario(payload, id);
    if (problema) {
      errBox.textContent = problema;
      errBox.style.display = "block";
      return;
    }

    // RF 14: desactivar una cuenta desde Editar también pide confirmación Sí/No
    const original = id ? listaUsuarios.find(u => String(u.id_usuario) === String(id)) : null;
    if (original && original.estado === "Activo" && payload.estado === "Inactivo") {
      mostrarConfirmacion({
        titulo: "Desactivar cuenta",
        mensaje: `¿Seguro que deseas desactivar la cuenta de "${original.nombre_usuario}"? Ya no podrá iniciar sesión.`,
        textoConfirmar: "Sí, desactivar",
        nota: "Puedes volver a activarla después.",
        onConfirmar: () => guardarUsuario(id, payload, errBox),
      });
      return;
    }
    await guardarUsuario(id, payload, errBox);
  });
});

async function guardarUsuario(id, payload, errBox) {
    try {
      const resp = await fetch(id ? `${API_USUARIOS}/${id}` : API_USUARIOS, {
        method: id ? "PUT" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await leerJsonSeguro(resp);
      if (!resp.ok) throw new Error(mensajeError(data, "No se pudo guardar el usuario.", resp.status));

      cerrarModal("modal-usuario");
      mostrarMensajeUsuarios(data.mensaje);
      await cargarUsuarios();
    } catch (err) {
      errBox.textContent = mensajeExcepcion(err, "No se pudo guardar el usuario.");
      errBox.style.display = "block";
    }
}