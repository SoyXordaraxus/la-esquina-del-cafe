"""
Estados del sistema: el único lugar donde se definen (SRS v1.1, RF 5 y RF 6).

Lote de insumo (lote_insumo.estado):
  Vigente   -> tiene saldo y no ha vencido; puede surtir ventas.
  Agotado   -> su saldo llegó a 0 (RF 5).
  Caducado  -> venció su fecha; queda bloqueado para ventas y se canaliza a merma (RF 6).

"Disponible" era el nombre anterior de "Vigente"; migraciones.py convierte las
filas antiguas.
"""

LOTE_VIGENTE = "Vigente"
LOTE_AGOTADO = "Agotado"
LOTE_CADUCADO = "Caducado"
ESTADOS_LOTE = (LOTE_VIGENTE, LOTE_AGOTADO, LOTE_CADUCADO)

# Nombre heredado (solo lo usa la migración de datos)
LOTE_ESTADO_ANTERIOR = "Disponible"
