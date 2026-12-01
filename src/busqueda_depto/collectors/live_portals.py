"""Colector en vivo multi-perfil (Departamentos y Casas) para Toctoc y Portal Inmobiliario."""

from __future__ import annotations

import copy
import json
import re
import time
from typing import Any

from bs4 import BeautifulSoup
import requests

from ..models import RawListing
from ..normalize import parse_money_to_clp, strip_accents

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-CL,es;q=0.9",
}

_COMUNA_SLUGS = {
    "Ñuñoa": "nunoa",
    "Nunoa": "nunoa",
    "Santiago": "santiago",
    "Providencia": "providencia",
    "La Reina": "la-reina",
}


def _safe_int(val: Any) -> int | None:
    if val is None:
        return None
    m = re.search(r"\d+", str(val))
    return int(m.group(0)) if m else None


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    m = re.search(r"\d+(?:[.,]\d+)?", str(val))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", "."))
    except ValueError:
        return None


def parse_toctoc_results(
    html_text: str,
    comuna_default: str,
    precio_max_clp: int = 640000,
    max_fotos: int = 6,
    tipo_propiedad: str = "departamento",
    dormitorios_min: int = 2,
) -> list[RawListing]:
    """Extrae propiedades (departamento o casa) desde __NEXT_DATA__ de Toctoc."""
    soup = BeautifulSoup(html_text, "html.parser")
    nd = soup.find("script", id="__NEXT_DATA__")
    if not nd or not (nd.string or nd.get_text()):
        return []

    try:
        payload = json.loads(nd.string or nd.get_text())
    except ValueError:
        return []

    results = (
        payload.get("props", {})
        .get("pageProps", {})
        .get("propiedades", {})
        .get("results", [])
    )
    if not isinstance(results, list):
        return []

    listings: list[RawListing] = []
    for item in results:
        if not isinstance(item, dict):
            continue

        dorms_list = item.get("dormitorios") or []
        dorms = _safe_int(dorms_list[0]) if isinstance(dorms_list, list) and dorms_list else _safe_int(dorms_list)
        if dorms is not None and dorms < dormitorios_min:
            continue
        if dorms is None and tipo_propiedad == "departamento":
            continue

        banos_list = item.get("bannos") or []
        banos = _safe_int(banos_list[0]) if isinstance(banos_list, list) and banos_list else _safe_int(banos_list)

        sup_list = item.get("superficie") or []
        m2 = _safe_float(sup_list[0]) if isinstance(sup_list, list) and sup_list else _safe_float(sup_list)

        arriendo_raw: str | None = None
        clp_val: int | None = None
        precios = item.get("precios") or []
        if isinstance(precios, list):
            for pr in precios:
                if not isinstance(pr, dict):
                    continue
                if str(pr.get("prefix") or "").strip() == "$":
                    arriendo_raw = f"${pr.get('value')}"
                    clp_val = parse_money_to_clp(arriendo_raw, 38500.0)
                    break
            if arriendo_raw is None:
                for pr in precios:
                    if not isinstance(pr, dict):
                        continue
                    if str(pr.get("prefix") or "").strip().upper() == "UF":
                        arriendo_raw = f"{pr.get('value')} UF"
                        clp_val = parse_money_to_clp(arriendo_raw, 38500.0)
                        break

        if clp_val is not None and clp_val > precio_max_clp + 80000:
            continue

        url_ficha = str(item.get("urlFicha") or "").strip()
        if not url_ficha:
            continue
        if url_ficha.startswith("/"):
            url_ficha = f"https://www.toctoc.com{url_ficha}"

        fotos: list[str] = []
        seen_f: set[str] = set()
        galeria = item.get("galeriaImagenes") or []
        if isinstance(galeria, list):
            for f in galeria:
                u = str(f or "").strip()
                if u.startswith(("http://", "https://")) and u not in seen_f:
                    seen_f.add(u)
                    fotos.append(u)
                if len(fotos) >= max_fotos:
                    break
        if not fotos:
            img_p = item.get("imagenPrincipal")
            if isinstance(img_p, dict):
                u = str(img_p.get("src") or "").strip()
                if u.startswith(("http://", "https://")):
                    fotos.append(u)

        lat_val = item.get("latitud")
        lon_val = item.get("longitud")
        lat = float(lat_val) if lat_val not in (None, "") else None
        lon = float(lon_val) if lon_val not in (None, "") else None

        titulo = str(item.get("titulo") or "").strip()
        comuna = str(item.get("comuna") or comuna_default).strip()
        id_prop = item.get("idProperty") or item.get("hashId") or ""

        listings.append(
            RawListing(
                fuente="Toctoc",
                url=url_ficha,
                titulo=titulo,
                descripcion=str(item.get("description") or "").strip(),
                comuna=comuna,
                direccion=titulo,
                lat=lat,
                lon=lon,
                arriendo_raw=arriendo_raw,
                ggcc_raw=None,
                m2_utiles=m2,
                dormitorios=dorms,
                banos=banos,
                estacionamiento=None,
                id_externo=f"TOCTOC-{id_prop}" if id_prop else "",
                tipo_propiedad=tipo_propiedad,
                fotos=fotos,
            )
        )
    return listings


def parse_pi_search_html(
    html_text: str,
    comuna_default: str,
    max_fotos: int = 6,
    tipo_propiedad: str = "departamento",
    estacionamiento_default: int | None = 1,
) -> list[RawListing]:
    """Extrae tarjetas POLYCARD desde __NORDIC_RENDERING_CTX__ de Portal Inmobiliario."""
    soup = BeautifulSoup(html_text, "html.parser")
    sc = soup.find("script", id="__NORDIC_RENDERING_CTX__")
    if not sc:
        return []
    raw_script = (sc.string or sc.get_text() or "").strip()
    marker = "_n.ctx.r="
    idx = raw_script.find(marker)
    if idx == -1:
        return []

    try:
        obj, _ = json.JSONDecoder().raw_decode(raw_script[idx + len(marker):])
    except ValueError:
        return []

    results = (
        obj.get("appProps", {})
        .get("pageProps", {})
        .get("initialState", {})
        .get("results", [])
    )
    if not isinstance(results, list):
        return []

    listings: list[RawListing] = []
    for entry in results:
        if not isinstance(entry, dict) or entry.get("id") != "POLYCARD":
            continue
        pc = entry.get("polycard") or {}
        meta = pc.get("metadata") or {}
        url_path = str(meta.get("url") or "").strip()
        if not url_path:
            continue
        url = url_path if url_path.startswith(("http://", "https://")) else f"https://www.{url_path}"

        titulo = ""
        arriendo_raw: str | None = None
        dorms: int | None = None
        banos: int | None = None
        m2: float | None = None

        for comp in pc.get("components") or []:
            if not isinstance(comp, dict):
                continue
            ctype = comp.get("type")
            if ctype == "title":
                titulo = str((comp.get("title") or {}).get("text") or "").strip()
            elif ctype == "price":
                cp = (comp.get("price") or {}).get("current_price") or {}
                val = cp.get("value")
                curr = str(cp.get("currency") or "CLP").upper()
                if val is not None:
                    arriendo_raw = f"{val} UF" if curr in {"CLF", "UF"} else f"${val}"
            elif ctype == "attributes_list":
                texts = (comp.get("attributes_list") or {}).get("texts") or []
                for attr in texts:
                    low = strip_accents(str(attr))
                    if "dormitorio" in low:
                        dorms = _safe_int(low)
                    elif "bano" in low:
                        banos = _safe_int(low)
                    elif "m2" in low or "m²" in str(attr).lower():
                        m2 = _safe_float(low)

        fotos: list[str] = []
        pics = (pc.get("pictures") or {}).get("pictures") or []
        for p in pics[:max_fotos]:
            if isinstance(p, dict) and p.get("id"):
                fotos.append(f"https://http2.mlstatic.com/D_NQ_NP_2X_{p['id']}-O.webp")

        item_id = str(meta.get("id") or "").strip()
        listings.append(
            RawListing(
                fuente="PortalInmobiliario",
                url=url,
                titulo=titulo,
                descripcion="",
                comuna=comuna_default,
                direccion="",
                arriendo_raw=arriendo_raw,
                ggcc_raw=None,
                m2_utiles=m2,
                dormitorios=dorms if dorms is not None else (2 if tipo_propiedad == "departamento" else None),
                banos=banos,
                estacionamiento=estacionamiento_default,
                id_externo=item_id,
                tipo_propiedad=tipo_propiedad,
                fotos=fotos,
            )
        )
    return listings


def _extract_pi_gallery(html_text: str, max_fotos: int = 6) -> list[str]:
    """Extrae galería única de imágenes mlstatic de la ficha de detalle."""
    matches = re.findall(
        r'https://http2\.mlstatic\.com/D_NQ_NP_(?:2X_)?[^"\'\s<>]+-[FO][^"\'\s<>]*\.(?:webp|jpg)',
        html_text,
    )
    by_id: dict[str, str] = {}
    order: list[str] = []
    for url in matches:
        m_id = re.search(r"(\d+-MLC\d+_\d+)", url)
        key = m_id.group(1) if m_id else url
        if key not in by_id:
            by_id[key] = url
            order.append(key)
        elif "2X_" in url and "2X_" not in by_id[key]:
            by_id[key] = url
    return [by_id[k] for k in order[:max_fotos]]


def parse_pi_detail_html(
    html_text: str,
    base_raw: RawListing,
    max_fotos: int = 6,
) -> RawListing:
    """Enriquece un RawListing de Portal Inmobiliario con coordenadas, GGCC, mascotas y fotos."""
    out = copy.deepcopy(base_raw)
    soup = BeautifulSoup(html_text, "html.parser")

    m_latlon = re.search(r'"latitude"\s*:\s*(-33\.\d+)\s*,\s*"longitude"\s*:\s*(-70\.\d+)', html_text)
    if not m_latlon:
        m_latlon = re.search(r"center=(-33\.\d+)%2C(-70\.\d+)", html_text)
    if m_latlon:
        out.lat = float(m_latlon.group(1))
        out.lon = float(m_latlon.group(2))

    desc_el = soup.select_one("p.ui-pdp-description__content")
    desc_parts: list[str] = []
    if desc_el:
        desc_parts.append(" ".join(desc_el.get_text(" ", strip=True).split()))

    loc_el = soup.select_one("div.ui-vip-location__subtitle, .ui-vip-location p")
    if loc_el:
        loc_txt = " ".join(loc_el.get_text(" ", strip=True).split())
        if loc_txt:
            out.direccion = loc_txt

    for row in soup.select("tr.andes-table__row, li.ui-vpp-highlighted-specs__striped-list__row"):
        txt = " ".join(row.get_text(" ", strip=True).split())
        low = strip_accents(txt)
        if not txt:
            continue
        if low.startswith("gastos comunes"):
            out.ggcc_raw = txt.replace("Gastos comunes", "").strip()
        elif "admite mascotas" in low:
            if re.search(r"\bno\b", low):
                desc_parts.append("Admite mascotas: No.")
            elif re.search(r"\bsi\b", low):
                desc_parts.append("Admite mascotas: Sí.")
        elif low.startswith("bodegas"):
            val = _safe_int(low)
            if val and val > 0:
                out.bodega = True
        elif low.startswith("orientacion"):
            ori = txt.split()[-1].upper()
            ori_map = {"N": "Norte", "S": "Sur", "O": "Oriente", "E": "Oriente", "P": "Poniente", "NO": "Nororiente", "NP": "Norponiente"}
            out.orientacion = ori_map.get(ori, txt.split()[-1])
        elif low.startswith("superficie util"):
            val_m2 = _safe_float(low)
            if val_m2:
                out.m2_utiles = val_m2
        elif low.startswith("dormitorios"):
            val_d = _safe_int(low)
            if val_d is not None:
                out.dormitorios = val_d
        elif low.startswith("banos"):
            val_b = _safe_int(low)
            if val_b is not None:
                out.banos = val_b
        elif low.startswith("estacionamientos"):
            val_e = _safe_int(low)
            if val_e is not None:
                out.estacionamiento = val_e

    if desc_parts:
        out.descripcion = " ".join(desc_parts)

    gallery = _extract_pi_gallery(html_text, max_fotos=max_fotos)
    if gallery:
        def _pic_key(u: str) -> str:
            m = re.search(r"(\d+-MLC\d+_\d+)", u)
            return m.group(1) if m else u

        merged = list(gallery)
        seen_keys = {_pic_key(u) for u in merged}
        for existing_f in out.fotos:
            k = _pic_key(existing_f)
            if k not in seen_keys and len(merged) < max_fotos:
                seen_keys.add(k)
                merged.append(existing_f)
        out.fotos = merged[:max_fotos]

    return out


def _active_profiles(config: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    perfiles = config.get("perfiles_busqueda")
    if isinstance(perfiles, dict) and perfiles:
        out: list[tuple[str, dict[str, Any]]] = []
        for tipo, pcfg in perfiles.items():
            if isinstance(pcfg, dict) and bool(pcfg.get("activo", True)):
                out.append((strip_accents(tipo), pcfg))
        return out
    live_cfg = config.get("portales_live", {})
    return [("departamento", live_cfg)]


def collect_toctoc_profile(
    tipo_propiedad: str,
    profile_cfg: dict[str, Any],
    config: dict[str, Any],
    timeout: float = 10.0,
) -> list[RawListing]:
    """Consulta listados de Toctoc para un tipo de propiedad y perfil."""
    live_cfg = config.get("portales_live", {})
    comunas = profile_cfg.get("comunas") or live_cfg.get("comunas") or ["Ñuñoa", "Santiago"]
    precio_max = int(profile_cfg.get("precio_max_busqueda_clp", live_cfg.get("precio_max_busqueda_clp", 640000)))
    dorm_min = int(profile_cfg.get("dormitorios_min", config.get("dormitorios_min", 2)))
    max_fotos = int((config.get("media") or {}).get("max_fotos_por_aviso", 6))
    delay = float(live_cfg.get("delay_segundos", 0.35))

    collected: list[RawListing] = []
    for comuna in comunas:
        slug = _COMUNA_SLUGS.get(comuna, strip_accents(comuna))
        url = f"https://www.toctoc.com/arriendo/{tipo_propiedad}/metropolitana/{slug}"
        try:
            resp = requests.get(url, headers=_DEFAULT_HEADERS, timeout=timeout)
            if resp.status_code != 200:
                continue
            collected.extend(
                parse_toctoc_results(
                    resp.text,
                    comuna_default=comuna,
                    precio_max_clp=precio_max,
                    max_fotos=max_fotos,
                    tipo_propiedad=tipo_propiedad,
                    dormitorios_min=dorm_min,
                )
            )
            time.sleep(delay)
        except requests.RequestException:
            continue
    return collected


def collect_portalinmobiliario_profile(
    tipo_propiedad: str,
    profile_cfg: dict[str, Any],
    config: dict[str, Any],
    timeout: float = 10.0,
) -> list[RawListing]:
    """Consulta listados filtrados de Portal Inmobiliario para un perfil y enriquece fichas."""
    live_cfg = config.get("portales_live", {})
    comunas = profile_cfg.get("comunas") or live_cfg.get("comunas") or ["Ñuñoa", "Santiago"]
    precio_max = int(profile_cfg.get("precio_max_busqueda_clp", live_cfg.get("precio_max_busqueda_clp", 640000)))
    max_detalles = int(profile_cfg.get("max_detalles_pi_por_comuna", live_cfg.get("max_detalles_pi_por_comuna", 20)))
    max_fotos = int((config.get("media") or {}).get("max_fotos_por_aviso", 6))
    delay = float(live_cfg.get("delay_segundos", 0.35))

    collected: list[RawListing] = []
    for comuna in comunas:
        slug = _COMUNA_SLUGS.get(comuna, strip_accents(comuna))
        if tipo_propiedad == "departamento":
            search_url = (
                f"https://www.portalinmobiliario.com/arriendo/departamento/2-dormitorios/"
                f"{slug}-metropolitana/_PriceRange_0CLP-{precio_max}CLP_PARKING*LOTS_1-*"
            )
            estac_default: int | None = 1
        else:
            search_url = (
                f"https://www.portalinmobiliario.com/arriendo/{tipo_propiedad}/"
                f"{slug}-metropolitana/_PriceRange_0CLP-{precio_max}CLP"
            )
            estac_default = None

        try:
            resp = requests.get(search_url, headers=_DEFAULT_HEADERS, timeout=timeout)
            if resp.status_code != 200:
                continue
            items = parse_pi_search_html(
                resp.text,
                comuna_default=comuna,
                max_fotos=max_fotos,
                tipo_propiedad=tipo_propiedad,
                estacionamiento_default=estac_default,
            )
        except requests.RequestException:
            continue

        for raw in items[:max_detalles]:
            try:
                det_resp = requests.get(raw.url, headers=_DEFAULT_HEADERS, timeout=timeout)
                if det_resp.status_code == 200:
                    raw = parse_pi_detail_html(det_resp.text, raw, max_fotos=max_fotos)
                time.sleep(delay)
            except requests.RequestException:
                pass
            collected.append(raw)

    return collected


def collect_live_portals(
    config: dict[str, Any],
    offline: bool = False,
    skip_web: bool = False,
) -> list[RawListing]:
    """Orquesta Toctoc y Portal Inmobiliario para todos los perfiles activos."""
    live_cfg = config.get("portales_live", {})
    if offline or skip_web or not bool(live_cfg.get("habilitado", True)):
        return []

    results: list[RawListing] = []
    for tipo, profile_cfg in _active_profiles(config):
        results.extend(collect_toctoc_profile(tipo, profile_cfg, config))
        results.extend(collect_portalinmobiliario_profile(tipo, profile_cfg, config))
    return results
