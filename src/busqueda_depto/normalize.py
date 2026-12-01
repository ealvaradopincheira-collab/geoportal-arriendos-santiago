"""Normalización monetaria, extracción de atributos y clasificador NLP para gato."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any

from .models import ProcessedListing, RawListing


def strip_accents(text: str) -> str:
    """Elimina tildes y diacríticos manteniendo texto limpio en minúsculas."""
    norm = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).lower().strip()


def normalize_comuna(comuna: str, texto_respaldo: str = "") -> str:
    """Normaliza la comuna objetivo a 'Ñuñoa', 'Santiago' u otra cadena limpia."""
    raw = strip_accents(comuna)
    if "nunoa" in raw:
        return "Ñuñoa"
    if "santiago" in raw:
        return "Santiago"
    if "providencia" in raw:
        return "Providencia"

    fallback = strip_accents(texto_respaldo)
    if "nunoa" in fallback:
        return "Ñuñoa"
    if "santiago" in fallback:
        return "Santiago"
    return (comuna or "Desconocida").strip()


def parse_money_to_clp(raw_value: str | int | float | None, uf_value: float) -> int | None:
    """Convierte montos en CLP ('$550.000', '550000') o UF ('15,5 UF', '15.5 UF') a CLP."""
    if raw_value is None:
        return None
    if isinstance(raw_value, (int, float)):
        val = float(raw_value)
        if val <= 0:
            return None
        # Valores pequeños sin unidad explícita (< 1000) se asumen UF
        if val < 1000:
            return int(round(val * uf_value))
        return int(round(val))

    text = strip_accents(str(raw_value))
    if not text:
        return None

    is_uf = "uf" in text
    match = re.search(r"(\d{1,3}(?:[.\s]\d{3})+|\d+(?:[.,]\d+)?)", text)
    if not match:
        return None

    num_str = match.group(1).replace(" ", "")
    if is_uf:
        num_str = num_str.replace(".", "").replace(",", ".") if "," in num_str else num_str.replace(",", ".")
        # Si tenía formato tipo 15.5 sin separador de miles, float funciona directo
        try:
            return int(round(float(num_str) * uf_value))
        except ValueError:
            return None

    # En CLP: '550.000' -> '550000'
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", num_str):
        num_str = num_str.replace(".", "")
    elif re.fullmatch(r"\d{1,3}(?:,\d{3})+", num_str):
        num_str = num_str.replace(",", "")
    else:
        num_str = num_str.replace(".", "").replace(",", ".")

    try:
        val = float(num_str)
    except ValueError:
        return None

    if val <= 0:
        return None
    if val < 1000:
        return int(round(val * uf_value))
    return int(round(val))


_RE_FALSO_2D = re.compile(
    r"(?:"
    r"1\s*(?:d|dormitorio|pieza)\s*\+\s*(?:home\s*office|escritorio|estudio|estar)"
    r"|(?:home\s*office|escritorio)\s*(?:como|habilitado\s+como)?\s*(?:2|segundo)\s*dormitorio"
    r"|depto\s*estudio|departamento\s*estudio|monoambiente"
    r"|2\s*ambientes\s*/\s*1\s*dormitorio"
    r")",
    re.IGNORECASE,
)

_RE_ESTAC_OPCIONAL = re.compile(
    r"estacionamiento\s+(?:opcional|aparte|adicional|por\s+separado)",
    re.IGNORECASE,
)

_RE_GATO_PROHIBIDO = re.compile(
    r"(?:"
    r"no\s+(?:se\s+)?(?:aceptan|permiten|admiten)\s+mascotas?"
    r"|admite\s+mascotas\s*:?\s*no\b"
    r"|sin\s+mascotas?"
    r"|prohibid[oa]s?\s+(?:las\s+)?mascotas?"
    r"|no\s+pet\s*friendly"
    r")",
    re.IGNORECASE,
)

_RE_GATO_APTO = re.compile(
    r"(?:"
    r"(?:se\s+)?(?:aceptan|permiten|admiten)\s+(?:todo\s+tipo\s+de\s+)?(?:mascotas?|gatos?)"
    r"|admite\s+mascotas\s*:?\s*si\b"
    r"|pet\s*[-]?\s*friendly"
    r"|apto\s+(?:para\s+)?(?:mascotas?|gatos?)"
    r"|gatos?\s*(?:ok|bienvenidos?|permitidos?|conversable)"
    r"|mascota\s+(?:pequena|chica)?\s*(?:o\s+gato)?\s*(?:ok|conversable)?"
    r")",
    re.IGNORECASE,
)

_RE_MALLAS = re.compile(
    r"mallas?\s*(?:de\s*seguridad|protectoras?|instaladas?)",
    re.IGNORECASE,
)

_RE_TERRAZA_CERRADA = re.compile(
    r"(?:terraza|balcon)\s*(?:cerrad[oa]|vidriad[oa]|con\s+cierre)",
    re.IGNORECASE,
)

_RE_LAVADORA = re.compile(
    r"conexi[oó]n\s*(?:a|para)?\s*lavadora|logia\s+con\s+conexi[oó]n",
    re.IGNORECASE,
)

_RE_BODEGA = re.compile(r"\bbodega\b", re.IGNORECASE)

_RE_DUENO_DIRECTO = re.compile(
    r"duen[oa]\s*direct[oa]|trato\s*directo|sin\s*comisi[oó]n",
    re.IGNORECASE,
)


def classify_cat_policy(text: str) -> tuple[str, bool, bool]:
    """Clasifica política de gato en 3 estados y detecta mallas/terraza cerrada."""
    clean = strip_accents(text)
    mallas = bool(_RE_MALLAS.search(clean))
    terraza_cerrada = bool(_RE_TERRAZA_CERRADA.search(clean))

    if _RE_GATO_PROHIBIDO.search(clean):
        return "Descartado", mallas, terraza_cerrada
    if _RE_GATO_APTO.search(clean):
        return "Apto", mallas, terraza_cerrada
    return "Por confirmar", mallas, terraza_cerrada


def _normalize_street(direccion: str) -> str:
    clean = strip_accents(direccion)
    clean = re.sub(r"\b(av\.?|avenida|calle|pasaje|pje\.?|numero|nro\.?|n°)\b", " ", clean)
    clean = re.sub(r"[^a-z0-9\s]", " ", clean)
    tokens = [tok for tok in clean.split() if tok]
    # Redondear número de calle a la decena para tolerar pequeñas diferencias de numeración
    normalized_tokens: list[str] = []
    for tok in tokens:
        if tok.isdigit() and len(tok) >= 2:
            rounded = str((int(tok) // 10) * 10)
            normalized_tokens.append(rounded)
        else:
            normalized_tokens.append(tok)
    return " ".join(normalized_tokens[:4])


def get_profile_config(config: dict[str, Any], tipo_propiedad: str = "departamento") -> dict[str, Any]:
    """Combina parámetros globales de config con los específicos del perfil de propiedad."""
    merged = dict(config)
    perfiles = config.get("perfiles_busqueda") or {}
    perfil = perfiles.get(tipo_propiedad)
    if isinstance(perfil, dict):
        merged.update(perfil)
    return merged


def build_fingerprint(
    comuna: str,
    direccion: str,
    m2_utiles: float | None,
    dormitorios: int,
    banos: int,
    fallback_url: str,
    tipo_propiedad: str = "departamento",
) -> str:
    """Genera llave de deduplicación multiportal estable separada por tipo_propiedad."""
    street = _normalize_street(direccion)
    tipo = strip_accents(tipo_propiedad or "departamento")
    if not street:
        base = f"{tipo}|url|{strip_accents(fallback_url)}"
    else:
        bucket_m2 = int(round((m2_utiles or 0.0) / 4.0) * 4)
        base = f"{tipo}|{strip_accents(comuna)}|{street}|{bucket_m2}|{dormitorios}|{banos}"
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:16]


def _extract_int_from_text(text: str, patterns: list[str]) -> int | None:
    clean = strip_accents(text)
    for pat in patterns:
        m = re.search(pat, clean)
        if m:
            return int(m.group(1))
    return None


def _extract_orientation(text: str) -> str:
    clean = strip_accents(text)
    for ori in ("nororiente", "norponiente", "suroriente", "surponiente", "norte", "oriente", "sur", "poniente"):
        if re.search(rf"\b{ori}\b", clean):
            return ori.capitalize()
    return ""


def _extract_ggcc_from_text(clean_text: str, uf_value: float) -> int | None:
    """Extrae GGCC reales mencionados en la descripción dentro de [25.000, 350.000] CLP."""
    pat = re.compile(
        r"(?:gastos?\s*(?:comunes|omunes)|gasto\s+comun|gg\.?\s*cc\.?|g\.?\s*c\.)"
        r"[^0-9$]{0,35}?"
        r"(\$\s*\d{2,3}(?:\.\d{3})+|\d{2,3}\.\d{3}|\d+(?:[.,]\d+)?\s*uf)",
        re.IGNORECASE,
    )
    for m in pat.finditer(clean_text):
        val = parse_money_to_clp(m.group(1), uf_value)
        if val is not None and 25000 <= val <= 350000:
            return val
    return None


def _detect_parking_from_text(clean_text: str) -> int:
    """Detecta estacionamiento propio ignorando 'estacionamiento de visitas' o negaciones."""
    if re.search(r"(?:sin|no\s+(?:incluye|tiene|cuenta\s+con))\s+estacionamiento", clean_text):
        return 0
    cleaned = re.sub(r"estacionamientos?\s+(?:de|para)\s+visitas?", " ", clean_text)
    if re.search(r"\b(?:estacionamiento|estacionamientos|estac\.?|parking)\b", cleaned):
        return 1
    return 0


def normalize_listing(
    raw: RawListing,
    uf_value: float,
    config: dict[str, Any],
) -> ProcessedListing:
    """Transforma un RawListing en ProcessedListing con montos, flags y fingerprint."""
    tipo_propiedad = strip_accents(raw.tipo_propiedad or "departamento") or "departamento"
    prof_cfg = get_profile_config(config, tipo_propiedad)

    full_text = f"{raw.titulo} {raw.descripcion}".strip()
    clean_text = strip_accents(full_text)

    comuna = normalize_comuna(raw.comuna, full_text)

    arriendo_clp = parse_money_to_clp(raw.arriendo_raw, uf_value)
    if arriendo_clp is None:
        m_arr = re.search(r"(\$\s*\d{3}(?:\.\d{3})+|\d+(?:[.,]\d+)?\s*uf)", clean_text)
        arriendo_clp = parse_money_to_clp(m_arr.group(1), uf_value) if m_arr else 0

    ggcc_clp = parse_money_to_clp(raw.ggcc_raw, uf_value)
    ggcc_estimado = False
    if ggcc_clp is None:
        ggcc_text = _extract_ggcc_from_text(clean_text, uf_value)
        if ggcc_text is not None:
            ggcc_clp = ggcc_text
            ggcc_estimado = False
        else:
            ggcc_map = prof_cfg.get("ggcc_estimado_por_comuna", {})
            ggcc_clp = int(ggcc_map.get(comuna, ggcc_map.get("default", 125000)))
            ggcc_estimado = ggcc_clp > 0

    dormitorios = raw.dormitorios
    if dormitorios is None:
        dormitorios = _extract_int_from_text(
            clean_text,
            [r"\b(\d)\s*d\b", r"\b(\d)\s*dormitorios?\b", r"\b(\d)\s*piezas?\b"],
        ) or 0

    falso_2d = bool(_RE_FALSO_2D.search(clean_text))
    if falso_2d:
        dormitorios = 1

    banos = raw.banos
    if banos is None:
        banos = _extract_int_from_text(clean_text, [r"\b(\d)\s*b\b", r"\b(\d)\s*banos?\b"]) or 1

    estacionamiento = raw.estacionamiento
    if estacionamiento is None:
        estacionamiento = _detect_parking_from_text(clean_text)

    estacionamiento_opcional = bool(_RE_ESTAC_OPCIONAL.search(clean_text))
    costo_estac_extra = (
        int(config.get("costo_estacionamiento_opcional_clp", 70000))
        if estacionamiento_opcional
        else 0
    )

    costo_total_clp = arriendo_clp + ggcc_clp + costo_estac_extra
    m2_utiles = float(raw.m2_utiles) if raw.m2_utiles is not None else None
    precio_por_m2 = round(costo_total_clp / m2_utiles, 1) if (m2_utiles and m2_utiles > 0) else None

    estado_gato, mallas_detectadas, terraza_cerrada = classify_cat_policy(full_text)
    bodega = bool(raw.bodega or _RE_BODEGA.search(clean_text))
    conexion_lavadora = bool(_RE_LAVADORA.search(clean_text))
    orientacion = raw.orientacion or _extract_orientation(clean_text)
    dueno_directo = bool(raw.dueno_directo or _RE_DUENO_DIRECTO.search(clean_text))

    fingerprint = build_fingerprint(
        comuna=comuna,
        direccion=raw.direccion,
        m2_utiles=m2_utiles,
        dormitorios=dormitorios,
        banos=banos,
        fallback_url=raw.url,
        tipo_propiedad=tipo_propiedad,
    )
    id_unico = raw.id_externo or hashlib.sha1(raw.url.encode("utf-8")).hexdigest()[:12]

    fotos_clean: list[str] = []
    seen_fotos: set[str] = set()
    for f_url in raw.fotos:
        cleaned_url = str(f_url or "").strip()
        if cleaned_url and cleaned_url not in seen_fotos:
            seen_fotos.add(cleaned_url)
            fotos_clean.append(cleaned_url)

    default_title = f"{'Casa' if tipo_propiedad == 'casa' else 'Departamento'} en {comuna}"

    return ProcessedListing(
        id_unico=id_unico,
        fingerprint=fingerprint,
        fuente=raw.fuente,
        url=raw.url,
        titulo=raw.titulo.strip() or default_title,
        descripcion=raw.descripcion.strip(),
        comuna=comuna,
        direccion=raw.direccion.strip(),
        lat=raw.lat,
        lon=raw.lon,
        arriendo_clp=arriendo_clp,
        ggcc_clp=ggcc_clp,
        ggcc_estimado=ggcc_estimado,
        costo_total_clp=costo_total_clp,
        m2_utiles=m2_utiles,
        precio_por_m2=precio_por_m2,
        dormitorios=dormitorios,
        banos=banos,
        estacionamiento=estacionamiento,
        estacionamiento_opcional=estacionamiento_opcional,
        falso_2d=falso_2d,
        bodega=bodega,
        conexion_lavadora=conexion_lavadora,
        orientacion=orientacion,
        dueno_directo=dueno_directo,
        estado_gato=estado_gato,
        mallas_detectadas=mallas_detectadas,
        terraza_cerrada=terraza_cerrada,
        estacion_cercana="",
        lineas_metro="",
        tier_metro=None,
        dist_caminable_m=None,
        minutos_caminata=None,
        minutos_providencia=None,
        minutos_la_reina=None,
        tipo_propiedad=tipo_propiedad,
        precio_inicial_clp=costo_total_clp,
        fotos=fotos_clean,
    )
