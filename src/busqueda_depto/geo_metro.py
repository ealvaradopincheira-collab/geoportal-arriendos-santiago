"""Cálculo espacial de cercanía al Metro, paraderos Red y geocodificación con caché local."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
import sqlite3
import time
from typing import Any

import requests

from .models import ProcessedListing


@dataclass(frozen=True)
class MetroStation:
    nombre: str
    lineas: str
    comuna: str
    tier: int
    minutos_providencia: int
    minutos_la_reina: int
    lat: float
    lon: float


@dataclass(frozen=True)
class BusStop:
    nombre: str
    eje: str
    recorridos: str
    destinos: str
    comuna: str
    lat: float
    lon: float


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distancia geodésica aproximada en metros (WGS84)."""
    r = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def load_metro_stations(geojson_path: str | Path) -> list[MetroStation]:
    """Carga estaciones de Metro desde GeoJSON EPSG:4326."""
    data = json.loads(Path(geojson_path).read_text(encoding="utf-8"))
    stations: list[MetroStation] = []
    for feat in data.get("features", []):
        props = feat.get("properties", {})
        coords = feat.get("geometry", {}).get("coordinates", [])
        if len(coords) < 2:
            continue
        lon, lat = float(coords[0]), float(coords[1])
        stations.append(
            MetroStation(
                nombre=str(props["nombre"]),
                lineas=str(props["lineas"]),
                comuna=str(props.get("comuna", "")),
                tier=int(props["tier"]),
                minutos_providencia=int(props["minutos_providencia"]),
                minutos_la_reina=int(props["minutos_la_reina"]),
                lat=lat,
                lon=lon,
            )
        )
    return stations


def load_bus_stops(geojson_path: str | Path) -> list[BusStop]:
    """Carga paraderos de locomoción Red Movilidad desde GeoJSON EPSG:4326."""
    path = Path(geojson_path)
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    stops: list[BusStop] = []
    for feat in data.get("features", []):
        props = feat.get("properties", {})
        coords = feat.get("geometry", {}).get("coordinates", [])
        if len(coords) < 2:
            continue
        lon, lat = float(coords[0]), float(coords[1])
        stops.append(
            BusStop(
                nombre=str(props["nombre"]),
                eje=str(props.get("eje", "")),
                recorridos=str(props.get("recorridos", "")),
                destinos=str(props.get("destinos", "")),
                comuna=str(props.get("comuna", "")),
                lat=lat,
                lon=lon,
            )
        )
    return stops


class GeocoderCache:
    """Caché persistente en SQLite para direcciones geocodificadas."""

    def __init__(self, conn: sqlite3.Connection, offline: bool = False) -> None:
        self.conn = conn
        self.offline = offline
        self._last_request_ts = 0.0

    def geocode(self, direccion: str, comuna: str) -> tuple[float | None, float | None]:
        query = f"{direccion}, {comuna}, Región Metropolitana, Chile".strip(", ")
        if not direccion.strip():
            return None, None

        row = self.conn.execute(
            "SELECT lat, lon FROM geocache WHERE query = ?",
            (query.lower(),),
        ).fetchone()
        if row is not None:
            return float(row[0]), float(row[1])

        if self.offline:
            return None, None

        elapsed = time.monotonic() - self._last_request_ts
        if elapsed < 1.05:
            time.sleep(1.05 - elapsed)

        try:
            resp = requests.get(
                "https://nominatim.openstreetmap.org/search",
                params={"q": query, "format": "json", "limit": 1},
                headers={"User-Agent": "busqueda-depto-personal/1.0"},
                timeout=6.0,
            )
            self._last_request_ts = time.monotonic()
            resp.raise_for_status()
            items = resp.json()
            if items:
                lat = float(items[0]["lat"])
                lon = float(items[0]["lon"])
                self.conn.execute(
                    "INSERT OR REPLACE INTO geocache (query, lat, lon) VALUES (?, ?, ?)",
                    (query.lower(), lat, lon),
                )
                self.conn.commit()
                return lat, lon
        except (requests.RequestException, ValueError, KeyError, IndexError):
            pass

        return None, None


def enrich_metro_connectivity(
    listing: ProcessedListing,
    stations: list[MetroStation],
    config: dict[str, Any],
    geocoder: GeocoderCache | None = None,
    bus_stops: list[BusStop] | None = None,
) -> ProcessedListing:
    """Asigna estación Metro y paradero Red más cercanos, distancias caminables y tiempos."""
    if (listing.lat is None or listing.lon is None) and geocoder is not None and listing.direccion:
        lat, lon = geocoder.geocode(listing.direccion, listing.comuna)
        listing.lat, listing.lon = lat, lon

    if listing.lat is None or listing.lon is None:
        return listing

    factor_peatonal = float(config.get("factor_peatonal", 1.25))

    if stations:
        best_station: MetroStation | None = None
        best_walk_m = float("inf")
        for st in stations:
            walk_m = haversine_m(listing.lat, listing.lon, st.lat, st.lon) * factor_peatonal
            if walk_m < best_walk_m:
                best_walk_m = walk_m
                best_station = st

        if best_station is not None:
            listing.estacion_cercana = best_station.nombre
            listing.lineas_metro = best_station.lineas
            listing.tier_metro = best_station.tier
            listing.dist_caminable_m = round(best_walk_m, 1)
            listing.minutos_caminata = round(best_walk_m / 80.0, 1)
            listing.minutos_providencia = best_station.minutos_providencia
            listing.minutos_la_reina = best_station.minutos_la_reina

    if bus_stops:
        best_stop: BusStop | None = None
        best_bus_m = float("inf")
        for stop in bus_stops:
            walk_m = haversine_m(listing.lat, listing.lon, stop.lat, stop.lon) * factor_peatonal
            if walk_m < best_bus_m:
                best_bus_m = walk_m
                best_stop = stop

        if best_stop is not None:
            listing.paradero_cercano = best_stop.nombre
            listing.recorridos_bus = best_stop.recorridos
            listing.destinos_bus = best_stop.destinos
            listing.dist_paradero_m = round(best_bus_m, 1)

    return listing
