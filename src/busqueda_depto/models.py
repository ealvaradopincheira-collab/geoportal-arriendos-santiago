"""Modelos de datos para avisos crudos y procesados."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RawListing:
    """Aviso tal como proviene de un colector (portales en vivo, IMAP, multifamily, inbox o demo)."""

    fuente: str
    url: str
    titulo: str = ""
    descripcion: str = ""
    comuna: str = ""
    direccion: str = ""
    lat: float | None = None
    lon: float | None = None
    arriendo_raw: str | int | float | None = None
    ggcc_raw: str | int | float | None = None
    m2_utiles: float | None = None
    dormitorios: int | None = None
    banos: int | None = None
    estacionamiento: int | None = None
    bodega: bool = False
    orientacion: str = ""
    dueno_directo: bool = False
    id_externo: str = ""
    tipo_propiedad: str = "departamento"
    fotos: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ProcessedListing:
    """Aviso normalizado, enriquecido con datos Geo-Metro, paraderos Red, fotos y puntaje."""

    id_unico: str
    fingerprint: str
    fuente: str
    url: str
    titulo: str
    descripcion: str
    comuna: str
    direccion: str
    lat: float | None
    lon: float | None
    arriendo_clp: int
    ggcc_clp: int
    ggcc_estimado: bool
    costo_total_clp: int
    m2_utiles: float | None
    precio_por_m2: float | None
    dormitorios: int
    banos: int
    estacionamiento: int
    estacionamiento_opcional: bool
    falso_2d: bool
    bodega: bool
    conexion_lavadora: bool
    orientacion: str
    dueno_directo: bool
    estado_gato: str  # "Apto" | "Por confirmar" | "Descartado"
    mallas_detectadas: bool
    terraza_cerrada: bool
    estacion_cercana: str
    lineas_metro: str
    tier_metro: int | None
    dist_caminable_m: float | None
    minutos_caminata: float | None
    minutos_providencia: int | None
    minutos_la_reina: int | None
    tipo_propiedad: str = "departamento"
    paradero_cercano: str = ""
    recorridos_bus: str = ""
    destinos_bus: str = ""
    dist_paradero_m: float | None = None
    score: float = 0.0
    categoria_presupuesto: str = "Excedido"  # "Dentro" | "Negociable" | "Excedido"
    motivo_descarte: str | None = None
    primera_deteccion: str = ""
    ultima_deteccion: str = ""
    dias_publicado: int = 0
    precio_inicial_clp: int = 0
    baja_precio_clp: int = 0
    es_nuevo: bool = True
    fuentes_alternativas: list[str] = field(default_factory=list)
    fotos: list[str] = field(default_factory=list)
    fotos_locales: list[str] = field(default_factory=list)
