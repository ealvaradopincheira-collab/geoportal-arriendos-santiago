"""Colector estructurado para archivos locales JSON/CSV y listados abiertos multifamily."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import time
from typing import Any

import requests

from ..models import RawListing


def _parse_photos_field(item: dict[str, Any]) -> list[str]:
    fotos: list[str] = []
    raw_list = item.get("fotos")
    if isinstance(raw_list, list):
        for entry in raw_list:
            u = str(entry or "").strip()
            if u and u not in fotos:
                fotos.append(u)
    elif isinstance(raw_list, str):
        for entry in raw_list.split(";"):
            u = entry.strip()
            if u and u not in fotos:
                fotos.append(u)
    principal = str(item.get("foto_principal") or "").strip()
    if principal and principal not in fotos:
        fotos.insert(0, principal)
    return fotos


def _raw_from_dict(item: dict[str, Any], default_fuente: str = "LocalImport") -> RawListing:
    return RawListing(
        fuente=str(item.get("fuente") or default_fuente),
        url=str(item.get("url") or ""),
        titulo=str(item.get("titulo") or ""),
        descripcion=str(item.get("descripcion") or ""),
        comuna=str(item.get("comuna") or ""),
        direccion=str(item.get("direccion") or ""),
        lat=float(item["lat"]) if item.get("lat") not in (None, "") else None,
        lon=float(item["lon"]) if item.get("lon") not in (None, "") else None,
        arriendo_raw=item.get("arriendo_raw") or item.get("arriendo"),
        ggcc_raw=item.get("ggcc_raw") or item.get("ggcc"),
        m2_utiles=float(item["m2_utiles"]) if item.get("m2_utiles") not in (None, "") else None,
        dormitorios=int(item["dormitorios"]) if item.get("dormitorios") not in (None, "") else None,
        banos=int(item["banos"]) if item.get("banos") not in (None, "") else None,
        estacionamiento=int(item["estacionamiento"]) if item.get("estacionamiento") not in (None, "") else None,
        bodega=str(item.get("bodega", "")).lower() in {"1", "true", "si", "sí"},
        orientacion=str(item.get("orientacion") or ""),
        dueno_directo=str(item.get("dueno_directo", "")).lower() in {"1", "true", "si", "sí"},
        id_externo=str(item.get("id_externo") or ""),
        fotos=_parse_photos_field(item),
    )


def load_local_inbox_feeds(inbox_dir: str | Path) -> list[RawListing]:
    """Carga feeds JSON o CSV exportados manualmente en la carpeta inbox/."""
    base = Path(inbox_dir)
    if not base.exists():
        return []

    listings: list[RawListing] = []
    for json_file in sorted(base.glob("*.json")):
        try:
            data = json.loads(json_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                for entry in data:
                    if isinstance(entry, dict) and entry.get("url"):
                        listings.append(_raw_from_dict(entry, default_fuente=json_file.stem))
        except (OSError, ValueError):
            continue

    for csv_file in sorted(base.glob("*.csv")):
        try:
            with csv_file.open("r", encoding="utf-8-sig", newline="") as fh:
                reader = csv.DictReader(fh)
                for row in reader:
                    if row.get("url"):
                        listings.append(_raw_from_dict(row, default_fuente=csv_file.stem))
        except OSError:
            continue

    return listings


def _fetch_public_json_respectfully(url: str, timeout: float = 6.0) -> list[dict[str, Any]]:
    """Consulta respetuosa a endpoints JSON configurables (sin evadir WAF/CAPTCHA)."""
    try:
        resp = requests.get(
            url,
            headers={"User-Agent": "busqueda-depto-personal/1.0 (uso personal no comercial)"},
            timeout=timeout,
        )
        if resp.status_code in (401, 403, 429) or resp.status_code >= 500:
            return []
        data = resp.json()
        if isinstance(data, list):
            return [d for d in data if isinstance(d, dict)]
        if isinstance(data, dict):
            for key in ("results", "items", "data", "properties"):
                if isinstance(data.get(key), list):
                    return [d for d in data[key] if isinstance(d, dict)]
    except (requests.RequestException, ValueError):
        return []
    return []


def collect_multifamily(
    inbox_dir: str | Path,
    config: dict[str, Any],
    offline: bool = False,
    skip_web: bool = False,
) -> list[RawListing]:
    """Combina archivos locales JSON/CSV con feeds abiertos configurados en config.yaml."""
    listings = load_local_inbox_feeds(inbox_dir)
    if offline or skip_web:
        return listings

    feeds = config.get("multifamily_feeds", [])
    for feed in feeds:
        if not isinstance(feed, dict) or not feed.get("url"):
            continue
        name = str(feed.get("nombre") or "Multifamily")
        items = _fetch_public_json_respectfully(str(feed["url"]))
        for entry in items:
            if entry.get("url"):
                listings.append(_raw_from_dict(entry, default_fuente=name))
        time.sleep(1.0)

    return listings
