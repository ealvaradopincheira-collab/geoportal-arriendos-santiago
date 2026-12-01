"""Exportador de datos GeoJSON, metadatos y bundle JS para el Geoportal WebGIS."""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from typing import Any, Iterable

from ..geo_metro import BusStop, MetroStation
from ..models import ProcessedListing


def _station_to_feature(st: MetroStation) -> dict[str, Any]:
    return {
        "type": "Feature",
        "properties": {
            "nombre": st.nombre,
            "lineas": st.lineas,
            "comuna": st.comuna,
            "tier": st.tier,
            "minutos_providencia": st.minutos_providencia,
            "minutos_la_reina": st.minutos_la_reina,
        },
        "geometry": {"type": "Point", "coordinates": [st.lon, st.lat]},
    }


def _bus_stop_to_feature(stop: BusStop) -> dict[str, Any]:
    return {
        "type": "Feature",
        "properties": {
            "nombre": stop.nombre,
            "eje": stop.eje,
            "recorridos": stop.recorridos,
            "destinos": stop.destinos,
            "comuna": stop.comuna,
        },
        "geometry": {"type": "Point", "coordinates": [stop.lon, stop.lat]},
    }


def _listing_to_feature(item: ProcessedListing) -> dict[str, Any]:
    remote_fotos = [u for u in item.fotos if str(u).startswith(("http://", "https://"))]
    return {
        "type": "Feature",
        "properties": {
            "id": item.id_unico,
            "tipo_propiedad": item.tipo_propiedad,
            "score": item.score,
            "banda": item.categoria_presupuesto,
            "fuente": item.fuente,
            "comuna": item.comuna,
            "direccion": item.direccion,
            "titulo": item.titulo,
            "arriendo_clp": item.arriendo_clp,
            "ggcc_clp": item.ggcc_clp,
            "ggcc_estimado": item.ggcc_estimado,
            "costo_total_clp": item.costo_total_clp,
            "m2_utiles": item.m2_utiles,
            "dormitorios": item.dormitorios,
            "banos": item.banos,
            "estacionamiento": item.estacionamiento,
            "bodega": item.bodega,
            "estado_gato": item.estado_gato,
            "mallas_detectadas": item.mallas_detectadas,
            "estacion_cercana": item.estacion_cercana,
            "lineas_metro": item.lineas_metro,
            "tier_metro": item.tier_metro,
            "dist_caminable_m": item.dist_caminable_m,
            "minutos_caminata": item.minutos_caminata,
            "minutos_providencia": item.minutos_providencia,
            "minutos_la_reina": item.minutos_la_reina,
            "paradero_cercano": item.paradero_cercano,
            "recorridos_bus": item.recorridos_bus,
            "dist_paradero_m": item.dist_paradero_m,
            "url": item.url,
            "fotos": remote_fotos,
        },
        "geometry": {"type": "Point", "coordinates": [float(item.lon), float(item.lat)]},
    }


def export_geoportal_data(
    listings: Iterable[ProcessedListing],
    stations: list[MetroStation],
    bus_stops: list[BusStop],
    config: dict[str, Any],
    uf_value: float,
    propiedades_path: str | Path,
    meta_path: str | Path,
    bundle_js_path: str | Path,
) -> dict[str, str]:
    """Exporta propiedades.geojson, meta.json y bundle_data.js para GitHub Pages y file://."""
    activos = [
        x
        for x in listings
        if x.motivo_descarte is None and x.lat is not None and x.lon is not None
    ]
    activos.sort(key=lambda x: (-x.score, x.costo_total_clp))

    propiedades_fc = {
        "type": "FeatureCollection",
        "name": "propiedades_arriendo_activas",
        "features": [_listing_to_feature(item) for item in activos],
    }
    estaciones_fc = {
        "type": "FeatureCollection",
        "name": "estaciones_metro_santiago_nunoa",
        "features": [_station_to_feature(st) for st in stations],
    }
    paraderos_fc = {
        "type": "FeatureCollection",
        "name": "paraderos_red_providencia_la_reina",
        "features": [_bus_stop_to_feature(bs) for bs in bus_stops],
    }

    conteos_tipo: dict[str, int] = {}
    for x in activos:
        conteos_tipo[x.tipo_propiedad] = conteos_tipo.get(x.tipo_propiedad, 0) + 1

    perfiles_meta: dict[str, Any] = {}
    for tipo, pcfg in (config.get("perfiles_busqueda") or {}).items():
        if isinstance(pcfg, dict):
            perfiles_meta[tipo] = {
                "activo": bool(pcfg.get("activo", True)),
                "etiqueta": pcfg.get("etiqueta", tipo.capitalize()),
                "presupuesto_objetivo": int(pcfg.get("presupuesto_total_objetivo", 700000)),
                "presupuesto_techo": int(pcfg.get("presupuesto_total_techo_negociable", 740000)),
                "dormitorios_min": int(pcfg.get("dormitorios_min", 2)),
                "comunas": list(pcfg.get("comunas", ["Ñuñoa", "Santiago"])),
                "activos": conteos_tipo.get(tipo, 0),
            }

    meta_payload = {
        "fecha_actualizacion": date.today().isoformat(),
        "uf_clp": round(float(uf_value), 2),
        "radio_metro_ideal_m": float(config.get("radio_metro_ideal_m", 800)),
        "radio_metro_max_m": float(config.get("radio_metro_max_m", 1050)),
        "factor_peatonal": float(config.get("factor_peatonal", 1.25)),
        "destinos_trabajo": list(config.get("destinos_trabajo") or []),
        "total_activos": len(activos),
        "conteos_por_tipo": conteos_tipo,
        "perfiles": perfiles_meta,
    }

    prop_file = Path(propiedades_path)
    meta_file = Path(meta_path)
    bundle_file = Path(bundle_js_path)
    for p in (prop_file, meta_file, bundle_file):
        p.parent.mkdir(parents=True, exist_ok=True)

    prop_file.write_text(json.dumps(propiedades_fc, ensure_ascii=False, indent=2), encoding="utf-8")
    meta_file.write_text(json.dumps(meta_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    bundle_obj = {
        "meta": meta_payload,
        "propiedades": propiedades_fc,
        "estaciones": estaciones_fc,
        "paraderos": paraderos_fc,
    }
    bundle_js = "window.GEOPORTAL_DATA = " + json.dumps(bundle_obj, ensure_ascii=False) + ";\n"
    bundle_file.write_text(bundle_js, encoding="utf-8")

    return {
        "propiedades": str(prop_file),
        "meta": str(meta_file),
        "bundle_js": str(bundle_file),
    }
