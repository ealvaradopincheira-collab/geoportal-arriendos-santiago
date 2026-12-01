"""Gestión de caché local de fotos, carga de fotos de visita y generación de galería demo."""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
from pathlib import Path
import time
from typing import Any, Iterable

from PIL import Image, ImageDraw, ImageFont
import requests

from .models import ProcessedListing

_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def _merge_unique(existing: list[str], extra: Iterable[str]) -> list[str]:
    merged = list(existing)
    seen = {str(x) for x in merged}
    for item in extra:
        s = str(item or "").strip()
        if s and s not in seen:
            seen.add(s)
            merged.append(s)
    return merged


def attach_local_inbox_photos(
    listing: ProcessedListing,
    inbox_fotos_dir: str | Path,
) -> list[str]:
    """Adjunta imágenes guardadas manualmente en inbox/fotos/<id_unico>/."""
    folder = Path(inbox_fotos_dir) / listing.id_unico
    if not folder.exists() or not folder.is_dir():
        return listing.fotos_locales

    found = [
        str(p.resolve())
        for p in sorted(folder.iterdir())
        if p.is_file() and p.suffix.lower() in _IMAGE_EXTS
    ]
    listing.fotos_locales = _merge_unique(listing.fotos_locales, found)
    return listing.fotos_locales


def cache_listing_photos(
    listing: ProcessedListing,
    media_dir: str | Path,
    config: dict[str, Any],
    offline: bool = False,
    max_fotos_override: int | None = None,
    sleep_s: float = 0.15,
) -> list[str]:
    """Descarga y redimensiona fotos remotas en media_dir/<id_unico>/ o reutiliza caché."""
    media_cfg = config.get("media", {})
    max_fotos = int(max_fotos_override if max_fotos_override is not None else media_cfg.get("max_fotos_por_aviso", 6))
    ancho_max = int(media_cfg.get("ancho_max_px", 800))
    calidad = int(media_cfg.get("calidad_jpeg", 80))
    descargar = bool(media_cfg.get("descargar_locales", True))

    target_dir = Path(media_dir) / listing.id_unico
    existing_files: list[str] = []
    if target_dir.exists() and target_dir.is_dir():
        existing_files = [
            str(p.resolve())
            for p in sorted(target_dir.iterdir())
            if p.is_file() and p.suffix.lower() in _IMAGE_EXTS
        ]

    if offline or not descargar or not listing.fotos:
        listing.fotos_locales = _merge_unique(listing.fotos_locales, existing_files)
        return listing.fotos_locales

    target_dir.mkdir(parents=True, exist_ok=True)
    saved_paths = list(existing_files)

    for idx, url in enumerate(listing.fotos[:max_fotos], start=1):
        out_file = target_dir / f"{idx:02d}.jpg"
        if out_file.exists():
            resolved = str(out_file.resolve())
            if resolved not in saved_paths:
                saved_paths.append(resolved)
            continue

        try:
            resp = requests.get(
                url,
                headers={"User-Agent": "busqueda-depto-personal/1.0"},
                timeout=6.0,
            )
            if resp.status_code != 200 or not resp.content:
                continue
            with Image.open(BytesIO(resp.content)) as im:
                rgb = im.convert("RGB")
                if rgb.width > ancho_max:
                    new_h = max(1, int(round(rgb.height * (ancho_max / rgb.width))))
                    rgb = rgb.resize((ancho_max, new_h), Image.Resampling.LANCZOS)
                rgb.save(out_file, format="JPEG", quality=calidad, optimize=True)
            saved_paths.append(str(out_file.resolve()))
            if sleep_s > 0:
                time.sleep(sleep_s)
        except Exception:
            continue

    listing.fotos_locales = _merge_unique(listing.fotos_locales, saved_paths)
    return listing.fotos_locales


def cache_photos_batch(
    listings: Iterable[ProcessedListing],
    media_dir: str | Path,
    config: dict[str, Any],
    offline: bool = False,
    only_active: bool = True,
    max_fotos_override: int | None = None,
    max_workers: int = 6,
) -> None:
    """Descarga y cachea en paralelo las fotos de múltiples avisos (por defecto solo activos)."""
    targets = [
        item
        for item in listings
        if (not only_active or item.motivo_descarte is None)
    ]
    if not targets:
        return

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [
            executor.submit(
                cache_listing_photos,
                item,
                media_dir,
                config,
                offline,
                max_fotos_override,
                0.0,
            )
            for item in targets
        ]
        for fut in as_completed(futures):
            try:
                fut.result()
            except Exception:
                continue


def encode_image_to_data_uri(
    path: str | Path,
    max_width: int | None = None,
    quality: int = 72,
) -> str | None:
    """Codifica una imagen local como data URI base64, recomprimiendo si se indica max_width."""
    p = Path(path)
    if not p.exists() or not p.is_file():
        return None
    if max_width is not None:
        try:
            with Image.open(p) as im:
                rgb = im.convert("RGB")
                if rgb.width > max_width:
                    new_h = max(1, int(round(rgb.height * (max_width / rgb.width))))
                    rgb = rgb.resize((max_width, new_h), Image.Resampling.LANCZOS)
                buf = BytesIO()
                rgb.save(buf, format="JPEG", quality=quality, optimize=True)
                b64 = base64.b64encode(buf.getvalue()).decode("ascii")
                return f"data:image/jpeg;base64,{b64}"
        except Exception:
            pass

    suffix = p.suffix.lower()
    mime = "image/jpeg" if suffix in {".jpg", ".jpeg"} else ("image/png" if suffix == ".png" else "image/webp")
    try:
        raw = p.read_bytes()
        b64 = base64.b64encode(raw).decode("ascii")
        return f"data:{mime};base64,{b64}"
    except OSError:
        return None


def _draw_demo_card(
    out_file: Path,
    listing: ProcessedListing,
    scene_title: str,
    scene_subtitle: str,
    palette: tuple[tuple[int, int, int], tuple[int, int, int]],
) -> None:
    width, height = 720, 450
    bg_top, accent = palette
    img = Image.new("RGB", (width, height), bg_top)
    draw = ImageDraw.Draw(img)

    # Gradiente simple / bloques arquitectónicos decorativos
    draw.rectangle([0, 290, width, height], fill=(241, 245, 249))
    draw.rectangle([0, 0, width, 54], fill=(30, 58, 90))
    draw.rectangle([38, 92, 340, 265], fill=accent, outline=(255, 255, 255), width=3)
    draw.rectangle([370, 92, 682, 265], fill=(248, 250, 252), outline=(203, 213, 225), width=2)

    # Ventana / silueta decorativa
    draw.rectangle([75, 120, 175, 235], fill=(224, 242, 254), outline=(255, 255, 255), width=2)
    draw.line([(125, 120), (125, 235)], fill=(255, 255, 255), width=2)
    draw.line([(75, 178), (175, 178)], fill=(255, 255, 255), width=2)

    font = ImageFont.load_default()
    header_txt = f"{listing.id_unico} | {listing.comuna} - ${listing.costo_total_clp:,}".replace(",", ".")
    draw.text((22, 18), header_txt, fill=(255, 255, 255), font=font)
    draw.text((392, 118), scene_title, fill=(15, 23, 42), font=font)
    draw.text((392, 152), scene_subtitle, fill=(51, 65, 85), font=font)
    draw.text((392, 192), f"Metro: {listing.estacion_cercana or '-'}", fill=(14, 116, 144), font=font)
    draw.text((392, 218), f"Gato: {listing.estado_gato}", fill=(22, 163, 74), font=font)
    draw.text(
        (24, 330),
        f"Vista demostrativa: {listing.direccion or listing.titulo}",
        fill=(30, 41, 59),
        font=font,
    )
    draw.text(
        (24, 365),
        "En modo real aqui se muestran las fotos del portal o de inbox/fotos/<ID>/",
        fill=(100, 116, 139),
        font=font,
    )

    out_file.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_file, format="JPEG", quality=82)


def ensure_demo_photos(
    listings: Iterable[ProcessedListing],
    demo_media_dir: str | Path,
) -> None:
    """Genera tarjetas fotográficas demo locales para que el carrusel funcione offline."""
    base = Path(demo_media_dir)
    scenes = [
        ("01_living.jpg", "Living / Comedor", "Orientacion luminosa y vista despejada", ((226, 232, 240), (14, 116, 144))),
        ("02_dormitorio2.jpg", "Segundo Dormitorio", "Dormitorio real con closet completo", ((219, 234, 254), (37, 99, 235))),
        ("03_balcon_mallas.jpg", "Balcon / Seguridad Gato", "Espacio apto para malla protectora", ((209, 250, 229), (15, 118, 110))),
        ("04_estacionamiento.jpg", "Estacionamiento", "Acceso vehicular subterraneo", ((254, 243, 199), (217, 119, 6))),
    ]

    for item in listings:
        item_dir = base / item.id_unico
        local_paths: list[str] = []
        for fname, title, sub, palette in scenes:
            out_file = item_dir / fname
            if not out_file.exists():
                _draw_demo_card(out_file, item, title, sub, palette)
            local_paths.append(str(out_file.resolve()))
        item.fotos_locales = _merge_unique(item.fotos_locales, local_paths)
