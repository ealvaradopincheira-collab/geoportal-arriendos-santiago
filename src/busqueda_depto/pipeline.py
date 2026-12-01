"""Orquestador principal del pipeline de búsqueda de departamentos."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import yaml

from .collectors import (
    collect_imap_and_eml,
    collect_live_portals,
    collect_manual_inbox,
    collect_multifamily,
)
from .db import connect_db, load_all_listings, save_listing_photos, upsert_listings
from .geo_metro import (
    GeocoderCache,
    enrich_metro_connectivity,
    load_bus_stops,
    load_metro_stations,
)
from .media_cache import (
    attach_local_inbox_photos,
    cache_listing_photos,
    cache_photos_batch,
    ensure_demo_photos,
)
from .models import ProcessedListing, RawListing
from .normalize import normalize_listing
from .outputs import (
    export_excel_crm,
    export_geoportal_data,
    export_map_html,
    generate_daily_report,
)
from .scoring import score_listing
from .uf_client import get_uf_value


def load_config(config_path: Path) -> dict[str, Any]:
    return yaml.safe_load(config_path.read_text(encoding="utf-8"))


def _resolve_path(base_dir: Path, raw_path: str) -> Path:
    p = Path(raw_path)
    return p if p.is_absolute() else (base_dir / p)


def _load_demo_listings(demo_path: Path) -> list[RawListing]:
    data = json.loads(demo_path.read_text(encoding="utf-8"))
    listings: list[RawListing] = []
    for item in data:
        listings.append(
            RawListing(
                fuente=str(item.get("fuente") or "Demo"),
                url=str(item.get("url") or ""),
                titulo=str(item.get("titulo") or ""),
                descripcion=str(item.get("descripcion") or ""),
                comuna=str(item.get("comuna") or ""),
                direccion=str(item.get("direccion") or ""),
                lat=item.get("lat"),
                lon=item.get("lon"),
                arriendo_raw=item.get("arriendo_raw"),
                ggcc_raw=item.get("ggcc_raw"),
                m2_utiles=item.get("m2_utiles"),
                dormitorios=item.get("dormitorios"),
                banos=item.get("banos"),
                estacionamiento=item.get("estacionamiento"),
                bodega=bool(item.get("bodega", False)),
                orientacion=str(item.get("orientacion") or ""),
                dueno_directo=bool(item.get("dueno_directo", False)),
                id_externo=str(item.get("id_externo") or ""),
                fotos=list(item.get("fotos") or []),
            )
        )
    return listings


def run_pipeline(
    config_path: str | Path,
    demo: bool = False,
    offline: bool = False,
    skip_imap: bool = False,
    skip_web: bool = False,
    export_only: bool = False,
    embed_photos: bool = False,
    download_photos: bool = False,
    portable: bool = False,
) -> dict[str, Any]:
    """Ejecuta recolección -> normalización -> Geo-Metro/Red -> fotos -> SQLite -> scoring -> salidas."""
    cfg_file = Path(config_path).resolve()
    base_dir = cfg_file.parent
    config = load_config(cfg_file)
    rutas = config.get("rutas", {})
    media_cfg = config.setdefault("media", {})
    if download_photos:
        media_cfg["descargar_locales"] = True

    estaciones_path = _resolve_path(base_dir, rutas.get("estaciones_geojson", "data/estaciones_metro.geojson"))
    paraderos_path = _resolve_path(base_dir, rutas.get("paraderos_geojson", "data/paraderos_red.geojson"))
    uf_cache_path = _resolve_path(base_dir, rutas.get("uf_cache", "data/uf_cache.json"))
    inbox_fotos_dir = _resolve_path(base_dir, rutas.get("inbox_fotos_dir", "inbox/fotos"))

    if demo:
        db_path = _resolve_path(base_dir, rutas.get("demo_db_path", "data/demo.db"))
        out_dir = _resolve_path(base_dir, rutas.get("demo_outputs_dir", "outputs/demo"))
        media_dir = _resolve_path(base_dir, rutas.get("demo_media_dir", "data/demo_media"))
    else:
        db_path = _resolve_path(base_dir, rutas.get("db_path", "data/departamentos.db"))
        out_dir = _resolve_path(base_dir, rutas.get("outputs_dir", "outputs"))
        media_dir = _resolve_path(base_dir, rutas.get("media_dir", "data/media"))

    stations = load_metro_stations(estaciones_path)
    bus_stops = load_bus_stops(paraderos_path)
    uf_value = get_uf_value(
        cache_path=uf_cache_path,
        fallback_clp=float(config.get("uf_fallback_clp", 38500)),
        offline=offline,
    )

    use_embed = bool(embed_photos or media_cfg.get("embed_base64_default", False))

    conn = connect_db(db_path)
    try:
        if not export_only:
            raw_listings: list[RawListing] = []
            if demo:
                demo_path = _resolve_path(base_dir, rutas.get("demo_listings", "data/demo_listings.json"))
                raw_listings = _load_demo_listings(demo_path)
            else:
                emails_dir = _resolve_path(base_dir, rutas.get("emails_dir", "inbox/emails"))
                inbox_dir = _resolve_path(base_dir, rutas.get("inbox_dir", "inbox"))
                manual_inbox = _resolve_path(base_dir, rutas.get("manual_inbox", "inbox/inbox_links.txt"))

                raw_listings.extend(
                    collect_live_portals(config=config, offline=offline, skip_web=skip_web)
                )
                raw_listings.extend(
                    collect_imap_and_eml(emails_dir=emails_dir, config=config, offline=offline, skip_imap=skip_imap)
                )
                raw_listings.extend(
                    collect_multifamily(inbox_dir=inbox_dir, config=config, offline=offline, skip_web=skip_web)
                )
                raw_listings.extend(
                    collect_manual_inbox(inbox_file=manual_inbox, offline=offline, skip_web=skip_web)
                )

            geocoder = GeocoderCache(conn, offline=offline)
            processed: list[ProcessedListing] = []
            for raw in raw_listings:
                item = normalize_listing(raw, uf_value=uf_value, config=config)
                item = enrich_metro_connectivity(
                    item,
                    stations=stations,
                    config=config,
                    geocoder=geocoder,
                    bus_stops=bus_stops,
                )
                attach_local_inbox_photos(item, inbox_fotos_dir)
                score_listing(item, config=config)
                processed.append(item)

            if processed:
                upsert_listings(conn, processed)

        all_listings = load_all_listings(conn)
        for item in all_listings:
            enrich_metro_connectivity(item, stations=stations, config=config, bus_stops=bus_stops)
            attach_local_inbox_photos(item, inbox_fotos_dir)
            score_listing(item, config=config)

        if demo:
            ensure_demo_photos(all_listings, media_dir)
        elif portable:
            prev_descargar = media_cfg.get("descargar_locales", False)
            media_cfg["descargar_locales"] = True
            try:
                cache_photos_batch(
                    all_listings,
                    media_dir=media_dir,
                    config=config,
                    offline=offline,
                    only_active=True,
                    max_fotos_override=4,
                )
            finally:
                media_cfg["descargar_locales"] = prev_descargar
        else:
            for item in all_listings:
                cache_listing_photos(item, media_dir=media_dir, config=config, offline=offline)

        for item in all_listings:
            save_listing_photos(conn, item.id_unico, item.fotos, item.fotos_locales, origen=item.fuente)
        conn.commit()

        excel_path = export_excel_crm(all_listings, out_dir / "seguimiento_deptos.xlsx")
        map_path = export_map_html(
            all_listings,
            stations=stations,
            output_path=out_dir / "mapa_candidatos.html",
            config=config,
            bus_stops=bus_stops,
            embed_photos=use_embed,
        )
        portable_path: Path | None = None
        if portable:
            portable_path = export_map_html(
                all_listings,
                stations=stations,
                output_path=out_dir / "mapa_compartible.html",
                config=config,
                bus_stops=bus_stops,
                embed_photos=True,
                portable=True,
            )
        report_path = generate_daily_report(
            all_listings,
            output_path=out_dir / "reporte_diario.md",
            uf_value=uf_value,
            is_demo=demo,
        )
        if demo:
            gp_prop = out_dir / "geoportal" / "propiedades.geojson"
            gp_meta = out_dir / "geoportal" / "meta.json"
            gp_bundle = out_dir / "geoportal" / "bundle_data.js"
        else:
            gp_prop = _resolve_path(base_dir, rutas.get("geoportal_propiedades", "data/propiedades.geojson"))
            gp_meta = _resolve_path(base_dir, rutas.get("geoportal_meta", "data/meta.json"))
            gp_bundle = _resolve_path(base_dir, rutas.get("geoportal_bundle_js", "data/bundle_data.js"))

        gp_paths = export_geoportal_data(
            all_listings,
            stations=stations,
            bus_stops=bus_stops,
            config=config,
            uf_value=uf_value,
            propiedades_path=gp_prop,
            meta_path=gp_meta,
            bundle_js_path=gp_bundle,
        )
    finally:
        conn.close()

    activos = [x for x in all_listings if x.motivo_descarte is None]
    summary: dict[str, Any] = {
        "total": len(all_listings),
        "activos": len(activos),
        "descartados": len(all_listings) - len(activos),
        "excel": str(excel_path),
        "mapa": str(map_path),
        "reporte": str(report_path),
        "db": str(db_path),
        "geoportal": gp_paths,
    }
    if portable_path is not None:
        summary["mapa_compartible"] = str(portable_path)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pipeline de búsqueda de departamentos Santiago/Ñuñoa")
    parser.add_argument("--config", default="config.yaml", help="Ruta al archivo config.yaml")
    parser.add_argument("--demo", action="store_true", help="Ejecuta con datos demo en data/demo.db y outputs/demo/")
    parser.add_argument("--offline", action="store_true", help="Desactiva consultas de red (mindicador, IMAP, web, Nominatim)")
    parser.add_argument("--skip-imap", action="store_true", help="Omite conexión IMAP aunque haya credenciales")
    parser.add_argument("--skip-web", action="store_true", help="Omite consultas HTTP a feeds o enlaces")
    parser.add_argument("--export-only", action="store_true", help="Solo regenera Excel, mapa y reporte desde la BD")
    parser.add_argument("--embed-photos", action="store_true", help="Embebe fotos locales en base64 dentro del mapa HTML para compartir")
    parser.add_argument("--download-photos", action="store_true", help="Descarga y redimensiona localmente las fotos de portales en data/media/")
    parser.add_argument("--portable", action="store_true", help="Descarga fotos de candidatos activos y genera mapa_compartible.html autocontenido")
    args = parser.parse_args(argv)

    summary = run_pipeline(
        config_path=args.config,
        demo=args.demo,
        offline=args.offline,
        skip_imap=args.skip_imap,
        skip_web=args.skip_web,
        export_only=args.export_only,
        embed_photos=args.embed_photos,
        download_photos=args.download_photos,
        portable=args.portable,
    )
    print(
        f"[OK] Procesados {summary['total']} avisos "
        f"(activos={summary['activos']}, descartados={summary['descartados']})"
    )
    print(f"     Excel : {summary['excel']}")
    print(f"     Mapa  : {summary['mapa']}")
    if "mapa_compartible" in summary:
        p_comp = Path(summary["mapa_compartible"])
        mb = p_comp.stat().st_size / (1024 * 1024)
        print(f"     Share : {p_comp} ({mb:.2f} MB)")
    print(f"     Report: {summary['reporte']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
