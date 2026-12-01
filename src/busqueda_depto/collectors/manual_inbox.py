"""Colector para links pegados manualmente en inbox/inbox_links.txt (con extracción de fotos)."""

from __future__ import annotations

import json
from pathlib import Path
import re
import time
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup
import requests

from ..models import RawListing
from ..normalize import strip_accents


def _infer_source(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if "portalinmobiliario" in host or "mercadolibre" in host:
        return "PortalInmobiliario"
    if "toctoc" in host:
        return "Toctoc"
    if "goplaceit" in host:
        return "GoPlaceIt"
    if "yapo" in host:
        return "Yapo"
    if "facebook" in host:
        return "FacebookMarketplace"
    return host or "InboxManual"


def _extract_images_from_jsonld(node: Any, out: list[str]) -> None:
    if isinstance(node, list):
        for elem in node:
            _extract_images_from_jsonld(elem, out)
    elif isinstance(node, dict):
        img = node.get("image")
        if isinstance(img, str) and img.startswith(("http://", "https://")):
            out.append(img.strip())
        elif isinstance(img, list):
            for entry in img:
                if isinstance(entry, str) and entry.startswith(("http://", "https://")):
                    out.append(entry.strip())
                elif isinstance(entry, dict) and isinstance(entry.get("url"), str):
                    out.append(entry["url"].strip())
        elif isinstance(img, dict) and isinstance(img.get("url"), str):
            out.append(img["url"].strip())
        for val in node.values():
            if isinstance(val, (dict, list)):
                _extract_images_from_jsonld(val, out)


def extract_photos_from_html(html_text: str) -> list[str]:
    """Extrae fotos desde OpenGraph, Twitter Cards y JSON-LD sin evadir bloqueos."""
    soup = BeautifulSoup(html_text, "html.parser")
    found: list[str] = []

    for script in soup.find_all("script", type="application/ld+json"):
        raw_json = script.string or script.get_text() or ""
        if not raw_json.strip():
            continue
        try:
            data = json.loads(raw_json)
            _extract_images_from_jsonld(data, found)
        except ValueError:
            continue

    for prop in ("og:image", "twitter:image"):
        for meta in soup.find_all("meta", attrs={"property": prop}):
            c = str(meta.get("content") or "").strip()
            if c.startswith(("http://", "https://")):
                found.append(c)
        for meta in soup.find_all("meta", attrs={"name": prop}):
            c = str(meta.get("content") or "").strip()
            if c.startswith(("http://", "https://")):
                found.append(c)

    deduped: list[str] = []
    seen: set[str] = set()
    for url in found:
        if url not in seen:
            seen.add(url)
            deduped.append(url)
    return deduped


def _enrich_from_html_respectfully(raw: RawListing) -> RawListing:
    """Lee meta OpenGraph/título/JSON-LD si el sitio responde 200 sin bloqueo."""
    try:
        resp = requests.get(
            raw.url,
            headers={"User-Agent": "busqueda-depto-personal/1.0"},
            timeout=5.0,
        )
        if resp.status_code != 200:
            return raw
        soup = BeautifulSoup(resp.text, "html.parser")
        og_title = soup.find("meta", property="og:title")
        og_desc = soup.find("meta", property="og:description")
        if not raw.titulo:
            if og_title and og_title.get("content"):
                raw.titulo = str(og_title["content"]).strip()
            elif soup.title and soup.title.string:
                raw.titulo = soup.title.string.strip()
        if og_desc and og_desc.get("content"):
            desc = str(og_desc["content"]).strip()
            raw.descripcion = f"{raw.descripcion} {desc}".strip()
        if raw.arriendo_raw is None:
            m = re.search(r"(\$\s*\d{3}(?:\.\d{3})+|\d+(?:[.,]\d+)?\s*UF)", f"{raw.titulo} {raw.descripcion}", re.I)
            if m:
                raw.arriendo_raw = m.group(1)
        if not raw.comuna:
            clean = strip_accents(f"{raw.titulo} {raw.descripcion}")
            if "nunoa" in clean:
                raw.comuna = "Ñuñoa"
            elif "santiago" in clean:
                raw.comuna = "Santiago"

        extracted_photos = extract_photos_from_html(resp.text)
        for photo_url in extracted_photos:
            if photo_url not in raw.fotos:
                raw.fotos.append(photo_url)
    except requests.RequestException:
        pass
    return raw


def collect_manual_inbox(
    inbox_file: str | Path,
    offline: bool = False,
    skip_web: bool = False,
) -> list[RawListing]:
    """Lee URL | arriendo | ggcc | comuna | direccion | notas | fotos_sep_punto_y_coma."""
    path = Path(inbox_file)
    if not path.exists():
        return []

    listings: list[RawListing] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        parts = [p.strip() for p in stripped.split("|")]
        url = parts[0]
        if not url.startswith(("http://", "https://")):
            continue

        arriendo = parts[1] if len(parts) > 1 and parts[1] else None
        ggcc = parts[2] if len(parts) > 2 and parts[2] else None
        comuna = parts[3] if len(parts) > 3 and parts[3] else ""
        direccion = parts[4] if len(parts) > 4 and parts[4] else ""
        notas = parts[5] if len(parts) > 5 and parts[5] else ""
        fotos_raw = parts[6] if len(parts) > 6 and parts[6] else ""
        fotos = [
            f.strip()
            for f in fotos_raw.split(";")
            if f.strip().startswith(("http://", "https://"))
        ]

        raw = RawListing(
            fuente=_infer_source(url),
            url=url,
            titulo=notas[:90] if notas else "",
            descripcion=notas,
            comuna=comuna,
            direccion=direccion,
            arriendo_raw=arriendo,
            ggcc_raw=ggcc,
            fotos=fotos,
        )
        if not offline and not skip_web:
            raw = _enrich_from_html_respectfully(raw)
            time.sleep(0.5)
        listings.append(raw)

    return listings
