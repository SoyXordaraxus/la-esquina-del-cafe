-- Esquema original (v1, antes de las correcciones de la matriz de pruebas), traducido a SQLite.
-- Lo usa prueba_migraciones.py para simular una base ya existente.

CREATE TABLE usuario (
    id_usuario INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre_usuario VARCHAR(50) NOT NULL UNIQUE,
    correo VARCHAR(50) NOT NULL UNIQUE,
    contrasena VARCHAR(100) NOT NULL,
    rol VARCHAR(30) NOT NULL, 
    estado VARCHAR(20) DEFAULT 'Activo',
    fecha_registro TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE proveedor (
    id_proveedor INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre VARCHAR(100) NOT NULL,
    contacto_nombre VARCHAR(100) NULL,
    telefono VARCHAR(20) NULL,
    correo VARCHAR(100) NULL,
    direccion VARCHAR(255) NULL
);

CREATE TABLE insumo (
    id_insumo INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre VARCHAR(100) NOT NULL,
    categoria VARCHAR(50) NOT NULL,
    unidad_medida VARCHAR(10) NOT NULL,          
    unidad_compra VARCHAR(10) NOT NULL DEFAULT 'pza', 
    factor_conversion DECIMAL(10,4) NOT NULL DEFAULT 1.0000, 
    es_perecedero BOOLEAN NOT NULL DEFAULT 1,
    minimo_reposicion DECIMAL(10,2) NOT NULL,
    estado VARCHAR(20) DEFAULT 'Activo'
);

CREATE TABLE lote_insumo (
    id_lote INTEGER PRIMARY KEY AUTOINCREMENT,
    id_insumo INT NOT NULL,
    id_proveedor INT NULL,
    cantidad_recibida DECIMAL(10,2) NOT NULL,
    cantidad_disponible DECIMAL(10,2) NOT NULL,
    costo_unitario DECIMAL(10,2) NOT NULL,
    fecha_entrada TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    caducidad DATE NULL,
    numero_factura VARCHAR(50) NULL,
    estado VARCHAR(20) NOT NULL DEFAULT 'Disponible', 
    CONSTRAINT fk_lote_insumo FOREIGN KEY (id_insumo) REFERENCES insumo(id_insumo),
    CONSTRAINT fk_lote_proveedor FOREIGN KEY (id_proveedor) REFERENCES proveedor(id_proveedor)
);

CREATE TABLE producto (
    id_producto INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre VARCHAR(100) NOT NULL,
    categoria VARCHAR(50) NOT NULL,
    precio_venta DECIMAL(10,2) NOT NULL,
    estado VARCHAR(20) DEFAULT 'activo'
);

CREATE TABLE receta (
    id_receta INTEGER PRIMARY KEY AUTOINCREMENT,
    id_producto INT NOT NULL,
    id_insumo INT NOT NULL,
    cantidad_necesaria DECIMAL(10,4) NOT NULL,
    CONSTRAINT fk_receta_producto FOREIGN KEY (id_producto) REFERENCES producto(id_producto) ON DELETE CASCADE,
    CONSTRAINT fk_receta_insumo FOREIGN KEY (id_insumo) REFERENCES insumo(id_insumo)
);

CREATE TABLE venta (
    id_venta INTEGER PRIMARY KEY AUTOINCREMENT,
    id_usuario INT NOT NULL,
    total DECIMAL(10,2) NOT NULL,
    forma_pago VARCHAR(30) NOT NULL,
    monto_recibido DECIMAL(10,2) NOT NULL,
    cambio DECIMAL(10,2) NOT NULL,
    estado VARCHAR(20) DEFAULT 'completada',
    fecha_emision_ticket TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_venta_usuario FOREIGN KEY (id_usuario) REFERENCES usuario(id_usuario)
);

CREATE TABLE detalle_venta (
    id_detalle INTEGER PRIMARY KEY AUTOINCREMENT,
    id_venta INT NOT NULL,
    id_producto INT NOT NULL,
    cantidad INT NOT NULL,
    precio_unitario DECIMAL(10,2) NOT NULL,
    subtotal DECIMAL(10,2) NOT NULL,
    CONSTRAINT fk_detalle_venta FOREIGN KEY (id_venta) REFERENCES venta(id_venta) ON DELETE CASCADE,
    CONSTRAINT fk_detalle_producto FOREIGN KEY (id_producto) REFERENCES producto(id_producto)
);

CREATE TABLE detalle_consumo_peps (
    id_consumo INTEGER PRIMARY KEY AUTOINCREMENT,
    id_detalle_venta INT NOT NULL,
    id_lote INT NOT NULL,
    cantidad_descontada DECIMAL(10,4) NOT NULL,
    costo_aplicado DECIMAL(10,2) NOT NULL,
    CONSTRAINT fk_peps_detalle FOREIGN KEY (id_detalle_venta) REFERENCES detalle_venta(id_detalle) ON DELETE CASCADE,
    CONSTRAINT fk_peps_lote FOREIGN KEY (id_lote) REFERENCES lote_insumo(id_lote)
);

CREATE TABLE movimiento_inventario (
    id_movimiento INTEGER PRIMARY KEY AUTOINCREMENT,
    id_insumo INT NOT NULL,
    id_lote INT NULL,
    id_venta INT NULL,
    id_usuario INT NOT NULL,
    tipo_movimiento VARCHAR(30) NOT NULL,
    cantidad DECIMAL(10,2) NOT NULL,
    motivo VARCHAR(255) NULL,
    fecha_movimiento TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_mov_insumo FOREIGN KEY (id_insumo) REFERENCES insumo(id_insumo),
    CONSTRAINT fk_mov_lote FOREIGN KEY (id_lote) REFERENCES lote_insumo(id_lote),
    CONSTRAINT fk_mov_venta FOREIGN KEY (id_venta) REFERENCES venta(id_venta),
    CONSTRAINT fk_mov_usuario FOREIGN KEY (id_usuario) REFERENCES usuario(id_usuario)
);

CREATE TABLE merma (
    id_merma INTEGER PRIMARY KEY AUTOINCREMENT,
    id_insumo INT NOT NULL,
    id_lote INT NULL,
    id_usuario INT NOT NULL,
    autorizado_por INT NULL,
    cantidad DECIMAL(10,2) NOT NULL,
    costo_perdida DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    motivo VARCHAR(255) NOT NULL,
    notas VARCHAR(255) NULL,
    fecha TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_merma_insumo FOREIGN KEY (id_insumo) REFERENCES insumo(id_insumo),
    CONSTRAINT fk_merma_lote FOREIGN KEY (id_lote) REFERENCES lote_insumo(id_lote),
    CONSTRAINT fk_merma_usuario FOREIGN KEY (id_usuario) REFERENCES usuario(id_usuario),
    CONSTRAINT fk_merma_autoriza FOREIGN KEY (autorizado_por) REFERENCES usuario(id_usuario)
);

CREATE TABLE corte_caja (
    id_corte INTEGER PRIMARY KEY AUTOINCREMENT,
    id_usuario INT NOT NULL,
    efectivo_esperado DECIMAL(10,2) NOT NULL,
    efectivo_fisico DECIMAL(10,2) NOT NULL,
    diferencia DECIMAL(10,2) NOT NULL,
    estado VARCHAR(20) DEFAULT 'cerrado',
    fecha_inicio TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    fecha_cierre TIMESTAMP NULL,
    CONSTRAINT fk_corte_usuario FOREIGN KEY (id_usuario) REFERENCES usuario(id_usuario)
);

CREATE TABLE alerta_inventario (
    id_alerta INTEGER PRIMARY KEY AUTOINCREMENT,
    id_insumo INT NOT NULL,
    tipo_alerta VARCHAR(50) NOT NULL,
    mensaje VARCHAR(255) NOT NULL,
    leida BOOLEAN DEFAULT 0,
    fecha_alerta TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_alerta_insumo FOREIGN KEY (id_insumo) REFERENCES insumo(id_insumo)
);

CREATE TABLE bitacora (
    id_bitacora INTEGER PRIMARY KEY AUTOINCREMENT,
    id_usuario INT NOT NULL,
    accion VARCHAR(60) NOT NULL,
    detalle VARCHAR(255) NOT NULL,
    fecha_hora TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_bitacora_usuario FOREIGN KEY (id_usuario) REFERENCES usuario(id_usuario)
);
