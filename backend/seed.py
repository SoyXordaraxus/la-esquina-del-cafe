from datetime import timedelta
from database import SessionLocal, engine, Base
from services.contrasenas import hashear
from services.tiempo import ahora_utc, hoy_local
from models import Usuario, Proveedor, Insumo, LoteInsumo, Producto, Receta, Merma, Bitacora
from services.venta_service import registrar_venta
from migraciones import aplicar_migraciones

def poblar_base(con_ventas: bool = True):
    """Crea las tablas y carga los datos iniciales. con_ventas=False omite las ventas del
    turno (para pruebas que necesitan una base sin ventas ni movimientos de venta)."""
    Base.metadata.create_all(engine)   # crea las tablas si no existen
    aplicar_migraciones(engine)        # índices, triggers y ajustes que create_all no hace
    db = SessionLocal()
    try:
        # Evitar duplicar registros si ya se ejecutó antes
        if db.query(Usuario).first():
            print("La base de datos ya contiene registros iniciales.")
            return

        # 1. Usuarios
        admin = Usuario(
            nombre_usuario="Andres Mosso",
            correo="admin@esquinadelcafe.mx",
            contrasena=hashear("admin123"),
            rol="Administrador",
            estado="Activo"
        )
        cajero = Usuario(
            nombre_usuario="Osvaldo Vazquez",
            correo="osvaldo@esquinadelcafe.mx",
            contrasena=hashear("cajero123"),
            rol="Cajero",
            estado="Activo"
        )
        db.add_all([admin, cajero])
        db.commit()
        db.refresh(admin)
        db.refresh(cajero)

        # 2. Proveedor
        prov = Proveedor(
            nombre="Distribuidora Café y Lácteos del Centro",
            contacto_nombre="Carlos Méndez",
            telefono="5512345678",
            correo="ventas@distribuidoracafe.mx",
            direccion="Av. Central 450, CDMX"
        )
        db.add(prov)
        db.commit()
        db.refresh(prov)

        # 3. Insumos. Un solo insumo por concepto y sin unidades en el nombre: la unidad
        # base (unidad_medida) ya la describe. Si el gramaje es la presentación, va entre
        # paréntesis: "Yogur natural (envase de 150 g)".
        # Convención del catálogo (RF 2): unidad_medida = unidad base (g, ml, pza);
        # unidad_compra + factor_conversion = cómo se compra (1 kg = 1000 g).
        # Las cantidades de lote y el mínimo van en unidad base; costo_unitario va
        # por unidad de compra (costo base = costo / factor).
        def insumo(nombre, categoria, base, compra, factor, perecedero, minimo):
            return Insumo(nombre=nombre, categoria=categoria, unidad_medida=base, unidad_compra=compra,
                          factor_conversion=factor, es_perecedero=perecedero, minimo_reposicion=minimo)

        arroz    = insumo("Arroz a granel",                  "Abarrotes", "g",   "kg",  1000, False, 100000)
        frijol   = insumo("Frijol negro a granel",           "Abarrotes", "g",   "kg",  1000, False, 100000)
        aceite   = insumo("Aceite vegetal (botella de 1 L)", "Abarrotes", "pza", "pza", 1,    False, 100)
        azucar   = insumo("Azúcar",                          "Abarrotes", "g",   "kg",  1000, False, 50000)
        yogur    = insumo("Yogur natural (envase de 150 g)", "Lácteos",   "pza", "pza", 1,    True,  40)
        q_crema  = insumo("Queso crema",                     "Lácteos",   "g",   "kg",  1000, True,  2000)
        cafe     = insumo("Café molido",                     "Café",      "g",   "kg",  1000, False, 1000)
        leche    = insumo("Leche entera",                    "Lácteos",   "ml",  "L",   1000, True,  3000)
        jarabe   = insumo("Jarabe de vainilla",              "Abarrotes", "ml",  "L",   1000, False, 500)
        pan      = insumo("Pan para panini",                 "Panadería", "pza", "paq", 10,   True,  10)
        queso    = insumo("Queso para panini",               "Lácteos",   "g",   "kg",  1000, True,  500)
        pastel   = insumo("Rebanada de pastel",              "Panadería", "pza", "pza", 1,    True,  5)
        harina   = insumo("Harina de trigo",                 "Abarrotes", "g",   "kg",  1000, False, 2000)
        mantequilla = insumo("Mantequilla",                  "Lácteos",   "g",   "kg",  1000, True,  500)
        huevo    = insumo("Huevo",                           "Abarrotes", "pza", "cja", 30,   True,  12)
        insumos = [arroz, frijol, aceite, azucar, yogur, q_crema, cafe, leche, jarabe, pan, queso, pastel,
                   harina, mantequilla, huevo]
        db.add_all(insumos)
        db.commit()
        for ins in insumos:
            db.refresh(ins)

        hoy = hoy_local()
        ahora = ahora_utc()

        # 4. Lotes PEPS (cantidades en unidad base; los vencidos quedan 'Caducado')
        def lote(ins, recibida, disponible, costo, dias_cad, factura, estado="Vigente", fecha_entrada=None):
            return LoteInsumo(
                id_insumo=ins.id_insumo, id_proveedor=prov.id_proveedor,
                cantidad_recibida=recibida, cantidad_disponible=disponible, costo_unitario=costo,
                caducidad=hoy + timedelta(days=dias_cad), numero_factura=factura, estado=estado,
                codigo_lote="L-" + factura.split("-")[1],   # FAC-1001 -> lote L-1001
                fecha_entrada=fecha_entrada or ahora,
            )

        lote_leche_caducada = lote(leche, 1000, 600, 20.00, -2, "FAC-1003", "Caducado", ahora - timedelta(days=12))
        lote_yogur_caducado = lote(yogur, 50, 24, 14.00, -1, "FAC-1006", "Caducado", ahora - timedelta(days=10))
        lotes = [
            lote(arroz,   200000, 180000,  24.00, 180, "FAC-1001"),
            lote(frijol,  150000, 110000,  32.00, 150, "FAC-1002"),
            lote_leche_caducada,
            lote(aceite,  160,    150,     38.00, 200, "FAC-1004"),
            lote(azucar,  80000,  60000,   26.00, 240, "FAC-1005"),
            lote_yogur_caducado,
            lote(q_crema, 5000,   2500,    65.00, 4,   "FAC-1008"),
            # costo_unitario por unidad de compra: $350/kg de café, $20/L de leche, etc.
            lote(cafe,    5000,   5000,   350.00, 120, "FAC-1009"),
            # Dos lotes vigentes de leche para ver el PEPS: se gasta primero el que caduca antes
            lote(leche,   6000,   2000,    20.00, 3,   "FAC-1010", fecha_entrada=ahora - timedelta(days=3)),
            lote(leche,   8000,   8000,    20.00, 10,  "FAC-1011"),
            lote(jarabe,  2000,   2000,   100.00, 200, "FAC-1012"),
            lote(pan,     40,     40,      60.00, 5,   "FAC-1013"),
            lote(queso,   2000,   2000,   160.00, 15,  "FAC-1014"),
            # Pastel: lote ya agotado a propósito -> aparece "Sin stock" en Caja
            lote(pastel,  12,     0,       18.00, 2,   "FAC-1015", "Agotado"),
            # Insumos del Panqué de mantequilla (casos del equipo evaluador)
            lote(harina,  10000,  10000,   18.00, 120, "FAC-1016"),
            lote(mantequilla, 2000, 2000, 180.00, 20,  "FAC-1017"),
            # 32 huevos: las ventas del seed usan 2 y quedan 30 (3 panqués más -> 28.5)
            lote(huevo,   32,     32,      90.00, 15,  "FAC-1018"),
        ]
        db.add_all(lotes)
        db.commit()

        # 5. Productos y recetas (cantidad por 1 unidad vendida, en unidad base)
        americano = Producto(nombre="Café americano",       categoria="Bebidas calientes", precio_venta=35.00)
        capuchino = Producto(nombre="Capuchino",            categoria="Bebidas calientes", precio_venta=45.00)
        latte     = Producto(nombre="Latte",                categoria="Bebidas calientes", precio_venta=50.00)
        frappe    = Producto(nombre="Frappé",               categoria="Bebidas frías",     precio_venta=60.00)
        panini    = Producto(nombre="Panini",               categoria="Alimentos",         precio_venta=55.00)
        pastel_p  = Producto(nombre="Pastel",               categoria="Alimentos",         precio_venta=40.00)
        panque    = Producto(nombre="Panqué de mantequilla", categoria="Alimentos",        precio_venta=35.00)
        productos = [americano, capuchino, latte, frappe, panini, pastel_p, panque]
        db.add_all(productos)
        db.commit()
        for p in productos:
            db.refresh(p)

        db.add_all([
            Receta(id_producto=americano.id_producto, id_insumo=cafe.id_insumo,   cantidad_necesaria=18),
            Receta(id_producto=capuchino.id_producto, id_insumo=cafe.id_insumo,   cantidad_necesaria=18),
            Receta(id_producto=capuchino.id_producto, id_insumo=leche.id_insumo,  cantidad_necesaria=150),
            Receta(id_producto=latte.id_producto,     id_insumo=cafe.id_insumo,   cantidad_necesaria=18),
            Receta(id_producto=latte.id_producto,     id_insumo=leche.id_insumo,  cantidad_necesaria=200),
            Receta(id_producto=frappe.id_producto,    id_insumo=cafe.id_insumo,   cantidad_necesaria=18),
            Receta(id_producto=frappe.id_producto,    id_insumo=leche.id_insumo,  cantidad_necesaria=150),
            Receta(id_producto=frappe.id_producto,    id_insumo=jarabe.id_insumo, cantidad_necesaria=30),
            Receta(id_producto=panini.id_producto,    id_insumo=pan.id_insumo,    cantidad_necesaria=1),
            Receta(id_producto=panini.id_producto,    id_insumo=queso.id_insumo,  cantidad_necesaria=50),
            Receta(id_producto=pastel_p.id_producto,  id_insumo=pastel.id_insumo, cantidad_necesaria=1),
            Receta(id_producto=panque.id_producto,    id_insumo=harina.id_insumo,      cantidad_necesaria=50),
            Receta(id_producto=panque.id_producto,    id_insumo=mantequilla.id_insumo, cantidad_necesaria=20),
            Receta(id_producto=panque.id_producto,    id_insumo=azucar.id_insumo,      cantidad_necesaria=25),
            Receta(id_producto=panque.id_producto,    id_insumo=huevo.id_insumo,       cantidad_necesaria=0.5),
        ])
        db.commit()

        # 6. Ventas del turno: ventas reales con detalle y consumo PEPS (mismo servicio
        # que usa Caja). Solo usan el Panqué para no alterar café, leche ni pan.
        if con_ventas:
            id_panque = panque.id_producto
            registrar_venta(db, cajero.id_usuario, "Efectivo", 100.00, [{"id_producto": id_panque, "cantidad": 2}])
            registrar_venta(db, cajero.id_usuario, "Tarjeta externa", None, [{"id_producto": id_panque, "cantidad": 1}])
            registrar_venta(db, cajero.id_usuario, "Efectivo", 35.00, [{"id_producto": id_panque, "cantidad": 1}])

        # 7. Mermas del mes
        mermas = [
            Merma(id_insumo=leche.id_insumo, id_lote=lote_leche_caducada.id_lote, id_usuario=admin.id_usuario, autorizado_por=admin.id_usuario,
                  cantidad=400, costo_perdida=8.00, motivo="Caducidad", notas="Caducidad en refrigerador"),
            Merma(id_insumo=yogur.id_insumo, id_lote=lote_yogur_caducado.id_lote, id_usuario=admin.id_usuario, autorizado_por=admin.id_usuario,
                  cantidad=10, costo_perdida=140.00, motivo="Daño en empaque", notas="Empaque dañado / caducado"),
        ]
        db.add_all(mermas)
        db.add(Bitacora(id_usuario=admin.id_usuario, accion="SISTEMA_INICIALIZADO", detalle="Carga de datos iniciales (seed.py)"))
        db.commit()

        print("¡Base de datos la_esquina_del_cafe poblada con éxito!")
    finally:
        db.close()

if __name__ == "__main__":
    poblar_base()