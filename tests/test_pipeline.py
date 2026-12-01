"""Pruebas unitarias y de integración para el pipeline busqueda_depto."""

from __future__ import annotations

from email.message import EmailMessage
from pathlib import Path
import sys

from openpyxl import load_workbook
import yaml

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from busqueda_depto.collectors.imap_alerts import parse_alert_email  # noqa: E402
from busqueda_depto.collectors.live_portals import (  # noqa: E402
    parse_pi_detail_html,
    parse_pi_search_html,
    parse_toctoc_results,
)
from busqueda_depto.collectors.manual_inbox import collect_manual_inbox, extract_photos_from_html  # noqa: E402
from busqueda_depto.db import connect_db, load_all_listings, upsert_listings  # noqa: E402
from busqueda_depto.geo_metro import (  # noqa: E402
    enrich_metro_connectivity,
    load_bus_stops,
    load_metro_stations,
)
from busqueda_depto.models import RawListing  # noqa: E402
from busqueda_depto.normalize import (  # noqa: E402
    classify_cat_policy,
    normalize_listing,
    parse_money_to_clp,
)
from busqueda_depto.outputs.excel_crm import export_excel_crm  # noqa: E402
from busqueda_depto.outputs.geoportal_export import export_geoportal_data  # noqa: E402
from busqueda_depto.outputs.map_html import _resolve_photo_sources  # noqa: E402
from busqueda_depto.pipeline import run_pipeline  # noqa: E402
from busqueda_depto.scoring import score_listing  # noqa: E402


def _load_cfg() -> dict:
    return yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))


def test_parse_money_clp_and_uf():
    uf = 38500.0
    assert parse_money_to_clp("$550.000", uf) == 550000
    assert parse_money_to_clp("550000", uf) == 550000
    assert parse_money_to_clp("15,5 UF", uf) == round(15.5 * uf)
    assert parse_money_to_clp("15.0 UF", uf) == round(15.0 * uf)
    assert parse_money_to_clp(None, uf) is None


def test_normalize_ggcc_imputation_falso_2d_and_optional_parking():
    cfg = _load_cfg()
    uf = 38500.0

    raw_falso = RawListing(
        fuente="PortalInmobiliario",
        url="https://ejemplo.local/1",
        titulo="1D + home office cerca Metro Ñuñoa",
        descripcion="1 dormitorio + home office, estacionamiento.",
        comuna="Ñuñoa",
        direccion="Av. Irarrázaval 3000",
        arriendo_raw="$520.000",
        ggcc_raw=None,
        dormitorios=2,
        estacionamiento=1,
    )
    proc_falso = normalize_listing(raw_falso, uf, cfg)
    assert proc_falso.ggcc_estimado is True
    assert proc_falso.ggcc_clp == 130000
    assert proc_falso.falso_2d is True
    assert proc_falso.dormitorios == 1

    raw_opt = RawListing(
        fuente="Toctoc",
        url="https://ejemplo.local/2",
        titulo="2D 2B con estacionamiento opcional",
        descripcion="2 dormitorios, estacionamiento opcional aparte.",
        comuna="Santiago",
        direccion="Santa Isabel 400",
        arriendo_raw="$510.000",
        ggcc_raw="$110.000",
        dormitorios=2,
        estacionamiento=1,
    )
    proc_opt = normalize_listing(raw_opt, uf, cfg)
    assert proc_opt.estacionamiento_opcional is True
    assert proc_opt.costo_total_clp == 510000 + 110000 + 70000


def test_cat_classifier_three_states_and_mallas():
    estado1, mallas1, _ = classify_cat_policy("Se aceptan mascotas, incluye mallas de seguridad instaladas.")
    assert estado1 == "Apto"
    assert mallas1 is True

    estado2, mallas2, _ = classify_cat_policy("Departamento luminoso 2D 2B con terraza cerrada.")
    assert estado2 == "Por confirmar"
    assert mallas2 is False

    estado3, _, _ = classify_cat_policy("Edificio estricto: no se aceptan mascotas.")
    assert estado3 == "Descartado"


def test_geo_metro_tiers_and_bus_stop_bonus():
    cfg = _load_cfg()
    assert cfg["radio_metro_ideal_m"] == 800
    stations = load_metro_stations(ROOT / "data" / "estaciones_metro.geojson")
    bus_stops = load_bus_stops(ROOT / "data" / "paraderos_red.geojson")
    assert len(bus_stops) == 18

    raw = RawListing(
        fuente="Demo",
        url="https://ejemplo.local/3",
        titulo="Depto junto a Metro Ñuñoa",
        descripcion="2 dormitorios, estacionamiento, acepta gato.",
        comuna="Ñuñoa",
        direccion="Av. Irarrázaval 3420",
        lat=-33.4538,
        lon=-70.6042,
        arriendo_raw="$550.000",
        ggcc_raw="$130.000",
        dormitorios=2,
        estacionamiento=1,
    )
    proc = normalize_listing(raw, 38500.0, cfg)
    proc = enrich_metro_connectivity(proc, stations, cfg, bus_stops=bus_stops)
    assert proc.estacion_cercana == "Ñuñoa"
    assert proc.tier_metro == 1
    assert proc.dist_caminable_m is not None
    assert proc.dist_caminable_m <= 800
    assert proc.paradero_cercano != ""
    assert proc.dist_paradero_m is not None
    assert proc.dist_paradero_m <= 350

    # El bonus de paradero Red se refleja cuando la conectividad Metro aún tiene margen (< 1.0), p. ej. Tier 2
    proc.tier_metro = 2
    score_with_bus, _, _ = score_listing(proc, cfg)
    proc.dist_paradero_m = 900.0
    score_without_bus, _, _ = score_listing(proc, cfg)
    assert score_with_bus > score_without_bus


def test_deduplication_merges_photos_and_price_drop(tmp_path: Path):
    cfg = _load_cfg()
    stations = load_metro_stations(ROOT / "data" / "estaciones_metro.geojson")
    db_file = tmp_path / "test.db"
    conn = connect_db(db_file)

    r1 = RawListing(
        fuente="PortalInmobiliario",
        url="https://ejemplo.local/p1",
        titulo="2D 2B Irarrázaval 3420",
        descripcion="Acepta mascotas.",
        comuna="Ñuñoa",
        direccion="Av. Irarrázaval 3420",
        lat=-33.4538,
        lon=-70.6042,
        arriendo_raw="$570.000",
        ggcc_raw="$130.000",
        m2_utiles=58,
        dormitorios=2,
        banos=2,
        estacionamiento=1,
        fotos=["https://img.local/f1.jpg"],
    )
    r2_dup = RawListing(
        fuente="GoPlaceIt",
        url="https://ejemplo.local/g1",
        titulo="2D 2B Avenida Irarrazaval 3420",
        descripcion="Acepta mascotas.",
        comuna="Ñuñoa",
        direccion="Avenida Irarrazaval 3420",
        lat=-33.4539,
        lon=-70.6041,
        arriendo_raw="$585.000",
        ggcc_raw="$130.000",
        m2_utiles=58,
        dormitorios=2,
        banos=2,
        estacionamiento=1,
        fotos=["https://img.local/f2.jpg", "https://img.local/f1.jpg"],
    )

    p1 = enrich_metro_connectivity(normalize_listing(r1, 38500.0, cfg), stations, cfg)
    p2 = enrich_metro_connectivity(normalize_listing(r2_dup, 38500.0, cfg), stations, cfg)
    score_listing(p1, cfg)
    score_listing(p2, cfg)

    upsert_listings(conn, [p1, p2], today_str="2026-12-01")
    all_day1 = load_all_listings(conn)
    assert len(all_day1) == 1
    assert all_day1[0].costo_total_clp == 700000
    assert len(all_day1[0].fuentes_alternativas) == 2
    assert all_day1[0].fotos == ["https://img.local/f1.jpg", "https://img.local/f2.jpg"]

    # Día 10: baja de precio de $40.000
    r1_drop = RawListing(
        fuente="PortalInmobiliario",
        url="https://ejemplo.local/p1",
        titulo="2D 2B Irarrázaval 3420",
        descripcion="Acepta mascotas.",
        comuna="Ñuñoa",
        direccion="Av. Irarrázaval 3420",
        lat=-33.4538,
        lon=-70.6042,
        arriendo_raw="$530.000",
        ggcc_raw="$130.000",
        m2_utiles=58,
        dormitorios=2,
        banos=2,
        estacionamiento=1,
    )
    p1_drop = enrich_metro_connectivity(normalize_listing(r1_drop, 38500.0, cfg), stations, cfg)
    score_listing(p1_drop, cfg)
    upsert_listings(conn, [p1_drop], today_str="2026-12-11")

    all_day10 = load_all_listings(conn)
    assert len(all_day10) == 1
    assert all_day10[0].baja_precio_clp == 40000
    assert all_day10[0].dias_publicado == 10
    conn.close()


def test_scoring_hard_discards():
    cfg = _load_cfg()
    stations = load_metro_stations(ROOT / "data" / "estaciones_metro.geojson")

    raw_expensive = RawListing(
        fuente="Demo",
        url="https://ejemplo.local/exp",
        titulo="2D 2B caro",
        descripcion="Acepta gato.",
        comuna="Ñuñoa",
        direccion="Av. Irarrázaval 3420",
        lat=-33.4538,
        lon=-70.6042,
        arriendo_raw="$650.000",
        ggcc_raw="$130.000",
        dormitorios=2,
        estacionamiento=1,
    )
    p_exp = enrich_metro_connectivity(normalize_listing(raw_expensive, 38500.0, cfg), stations, cfg)
    s_exp, band_exp, reason_exp = score_listing(p_exp, cfg)
    assert s_exp == 0.0
    assert band_exp == "Excedido"
    assert reason_exp is not None


def test_excel_preserves_manual_notes_across_runs(tmp_path: Path):
    cfg = _load_cfg()
    stations = load_metro_stations(ROOT / "data" / "estaciones_metro.geojson")
    raw = RawListing(
        fuente="Yapo",
        url="https://ejemplo.local/yapo-1",
        titulo="Arriendo directo 2D 2B Santa Isabel",
        descripcion="Trato directo, acepta gato, estacionamiento.",
        comuna="Santiago",
        direccion="Fray Camilo Henríquez 420",
        lat=-33.4486,
        lon=-70.6328,
        arriendo_raw="$540.000",
        ggcc_raw="$115.000",
        dormitorios=2,
        banos=2,
        estacionamiento=1,
        id_externo="YAPO-001",
    )
    proc = enrich_metro_connectivity(normalize_listing(raw, 38500.0, cfg), stations, cfg)
    score_listing(proc, cfg)

    xlsx_path = tmp_path / "seguimiento_deptos.xlsx"
    export_excel_crm([proc], xlsx_path)

    wb = load_workbook(xlsx_path)
    ws = wb["Seguimiento_Visitas"]
    headers = {ws.cell(row=1, column=c).value: c for c in range(1, ws.max_column + 1)}
    ws.cell(row=2, column=headers["Estado_Contacto"]).value = "Visitado"
    ws.cell(row=2, column=headers["Confirma_Gato_Mallas"]).value = "Dueño OK, falta instalar malla"
    ws.cell(row=2, column=headers["GGCC_Reales_Confirmados"]).value = 118000
    ws.cell(row=2, column=headers["Fecha_Visita"]).value = "2026-12-03"
    ws.cell(row=2, column=headers["Notas_Visita"]).value = "Buena luz norte, calle tranquila"
    wb.save(xlsx_path)

    proc.score = 88.5
    export_excel_crm([proc], xlsx_path)

    wb2 = load_workbook(xlsx_path)
    ws2 = wb2["Seguimiento_Visitas"]
    headers2 = {ws2.cell(row=1, column=c).value: c for c in range(1, ws2.max_column + 1)}
    assert ws2.cell(row=2, column=headers2["Estado_Contacto"]).value == "Visitado"
    assert ws2.cell(row=2, column=headers2["Confirma_Gato_Mallas"]).value == "Dueño OK, falta instalar malla"
    assert ws2.cell(row=2, column=headers2["GGCC_Reales_Confirmados"]).value == 118000
    assert ws2.cell(row=2, column=headers2["Fecha_Visita"]).value == "2026-12-03"
    assert ws2.cell(row=2, column=headers2["Notas_Visita"]).value == "Buena luz norte, calle tranquila"


def test_parse_alert_email_photos_and_manual_inbox(tmp_path: Path):
    msg = EmailMessage()
    msg["Subject"] = "Nueva alerta en Ñuñoa"
    msg["From"] = "alertas@portalinmobiliario.com"
    html = """
    <html><body>
      <img src="https://static.portalinmobiliario.com/logo.png" width="120" height="40" />
      <div class="card">
        <img src="https://http2.mlstatic.com/D_NQ_NP_123456-MLA-I.jpg" width="300" height="200" />
        <img src="https://tracking.ejemplo.cl/pixel.gif" width="1" height="1" />
        <a href="https://www.portalinmobiliario.com/MLC-999999">Depto 2D en Ñuñoa $560.000</a>
      </div>
    </body></html>
    """
    msg.add_alternative(html, subtype="html")
    parsed = parse_alert_email(msg)
    assert len(parsed) == 1
    assert parsed[0].fuente == "PortalInmobiliario"
    assert parsed[0].comuna == "Ñuñoa"
    assert parsed[0].arriendo_raw == "$560.000"
    assert parsed[0].fotos == ["https://http2.mlstatic.com/D_NQ_NP_123456-MLA-O.jpg"]

    inbox_txt = tmp_path / "inbox_links.txt"
    inbox_txt.write_text(
        "# comentario\n"
        "https://www.toctoc.com/propiedades/arriendo/123 | $550.000 | $120.000 | Ñuñoa | Chile España 300 | 2D 2B acepta gato | https://img.local/a.jpg;https://img.local/b.jpg\n",
        encoding="utf-8",
    )
    manual = collect_manual_inbox(inbox_txt, offline=True)
    assert len(manual) == 1
    assert manual[0].fuente == "Toctoc"
    assert manual[0].comuna == "Ñuñoa"
    assert manual[0].fotos == ["https://img.local/a.jpg", "https://img.local/b.jpg"]

    sample_html = """
    <html><head>
      <meta property="og:image" content="https://img.local/og.jpg" />
      <script type="application/ld+json">{"@type":"Apartment","image":["https://img.local/ld1.jpg","https://img.local/ld2.jpg"]}</script>
    </head></html>
    """
    assert extract_photos_from_html(sample_html) == [
        "https://img.local/ld1.jpg",
        "https://img.local/ld2.jpg",
        "https://img.local/og.jpg",
    ]


def test_end_to_end_demo_pipeline_and_embed_photos(tmp_path: Path):
    cfg = _load_cfg()
    cfg["rutas"]["estaciones_geojson"] = str(ROOT / "data" / "estaciones_metro.geojson")
    cfg["rutas"]["paraderos_geojson"] = str(ROOT / "data" / "paraderos_red.geojson")
    cfg["rutas"]["demo_listings"] = str(ROOT / "data" / "demo_listings.json")
    cfg["rutas"]["uf_cache"] = str(tmp_path / "uf_cache.json")
    cfg["rutas"]["demo_db_path"] = str(tmp_path / "demo.db")
    cfg["rutas"]["demo_media_dir"] = str(tmp_path / "demo_media")
    cfg["rutas"]["inbox_fotos_dir"] = str(tmp_path / "inbox_fotos")
    cfg["rutas"]["demo_outputs_dir"] = str(tmp_path / "outputs_demo")

    tmp_cfg = tmp_path / "config.yaml"
    tmp_cfg.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")

    summary = run_pipeline(config_path=tmp_cfg, demo=True, offline=True)
    assert summary["total"] == 9
    assert summary["activos"] >= 5
    assert summary["descartados"] >= 3
    assert Path(summary["excel"]).exists()
    assert Path(summary["mapa"]).exists()
    assert Path(summary["reporte"]).exists()

    map_html = Path(summary["mapa"]).read_text(encoding="utf-8")
    assert "mt1.google.com/vt/lyrs=y" in map_html
    assert "mt1.google.com/vt/lyrs=s" in map_html
    assert "server.arcgisonline.com/ArcGIS/rest/services/World_Imagery" in map_html
    assert "basemaps.cartocdn.com" not in map_html
    assert "tile.openstreetmap.org" not in map_html
    assert "depto-lightbox" in map_html
    assert "deptoOpenLightbox" in map_html
    assert "Paraderos Red (Guardia Vieja / Pepe Vila)" in map_html
    assert "Destinos Laborales (Guardia Vieja / Pepe Vila)" in map_html
    assert "800m / 1050m caminables" in map_html
    assert "01_living.jpg" in map_html

    # Probar modo portable con base64 embebido
    summary_embed = run_pipeline(config_path=tmp_cfg, demo=True, offline=True, export_only=True, embed_photos=True)
    map_embed = Path(summary_embed["mapa"]).read_text(encoding="utf-8")
    assert "data:image/jpeg;base64," in map_embed


def test_normalize_extracts_ggcc_and_ignores_visitor_parking():
    cfg = _load_cfg()
    uf = 38500.0

    # Extrae GGCC desde texto ("GASTOS OMUNES $ 90.000 APROX.") e ignora estacionamiento de visitas
    raw_vis = RawListing(
        fuente="Toctoc",
        url="https://ejemplo.local/visitas",
        titulo="2D 2B Ñuñoa",
        descripcion="Edificio con estacionamiento para visitas. GASTOS OMUNES $ 90.000 APROX. Admite mascotas: Sí.",
        comuna="Ñuñoa",
        direccion="Irarrázaval 2500",
        arriendo_raw="$550.000",
        ggcc_raw=None,
        dormitorios=2,
        estacionamiento=None,
    )
    proc_vis = normalize_listing(raw_vis, uf, cfg)
    assert proc_vis.ggcc_estimado is False
    assert proc_vis.ggcc_clp == 90000
    assert proc_vis.estacionamiento == 0
    assert proc_vis.estado_gato == "Apto"

    # "sin estacionamiento" + "Admite mascotas: No"
    raw_sin = RawListing(
        fuente="Toctoc",
        url="https://ejemplo.local/sin-est",
        titulo="2D 1B Santiago",
        descripcion="Sin estacionamiento. Admite mascotas: No.",
        comuna="Santiago",
        direccion="Portugal 500",
        arriendo_raw="$500.000",
        ggcc_raw=None,
        dormitorios=2,
        estacionamiento=None,
    )
    proc_sin = normalize_listing(raw_sin, uf, cfg)
    assert proc_sin.estacionamiento == 0
    assert proc_sin.estado_gato == "Descartado"


def test_parse_toctoc_and_pi_parsers():
    import json

    toctoc_payload = {
        "props": {
            "pageProps": {
                "propiedades": {
                    "results": [
                        {
                            "idProperty": 111,
                            "titulo": "Av. Irarrázaval 3100",
                            "comuna": "Ñuñoa",
                            "description": "2D 2B con estacionamiento, acepta gato. Gastos comunes $110.000",
                            "dormitorios": ["2"],
                            "bannos": ["2"],
                            "superficie": ["56"],
                            "precios": [{"prefix": "$", "value": "550.000"}],
                            "latitud": -33.454,
                            "longitud": -70.605,
                            "urlFicha": "/arriendo/departamento/metropolitana/nunoa/111",
                            "galeriaImagenes": [
                                "https://d1cfu8v5n1wsm.cloudfront.net/toctoc/f1.jpg",
                                "https://d1cfu8v5n1wsm.cloudfront.net/toctoc/f2.jpg",
                            ],
                        },
                        {
                            "idProperty": 222,
                            "titulo": "Estudio 1D",
                            "comuna": "Ñuñoa",
                            "dormitorios": ["1"],
                            "bannos": ["1"],
                            "precios": [{"prefix": "$", "value": "420.000"}],
                            "urlFicha": "https://www.toctoc.com/arriendo/222",
                        },
                    ]
                }
            }
        }
    }
    toctoc_html = f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(toctoc_payload)}</script></html>'
    tt_items = parse_toctoc_results(toctoc_html, comuna_default="Ñuñoa")
    assert len(tt_items) == 1
    assert tt_items[0].id_externo == "TOCTOC-111"
    assert tt_items[0].url == "https://www.toctoc.com/arriendo/departamento/metropolitana/nunoa/111"
    assert len(tt_items[0].fotos) == 2

    pi_state = {
        "appProps": {
            "pageProps": {
                "initialState": {
                    "results": [
                        {
                            "id": "POLYCARD",
                            "polycard": {
                                "metadata": {"id": "MLC999", "url": "portalinmobiliario.com/MLC-999-depto-_JM"},
                                "pictures": {"pictures": [{"id": "12345-MLC999_112026"}]},
                                "components": [
                                    {"type": "title", "title": {"text": "Depto 2D 2B Ñuñoa"}},
                                    {"type": "price", "price": {"current_price": {"value": 540000, "currency": "CLP"}}},
                                    {"type": "attributes_list", "attributes_list": {"texts": ["2 dormitorios", "2 baños", "54 m² útiles"]}},
                                ],
                            },
                        }
                    ]
                }
            }
        }
    }
    pi_search_html = f'<script id="__NORDIC_RENDERING_CTX__">_n.ctx.r={json.dumps(pi_state)}</script>'
    pi_items = parse_pi_search_html(pi_search_html, comuna_default="Ñuñoa")
    assert len(pi_items) == 1
    assert pi_items[0].id_externo == "MLC999"
    assert pi_items[0].estacionamiento == 1
    assert pi_items[0].fotos == ["https://http2.mlstatic.com/D_NQ_NP_2X_12345-MLC999_112026-O.webp"]

    pi_detail_html = """
    <html><body>
      <div class="ui-vip-location__subtitle">Av. Irarrázaval 3400, Ñuñoa</div>
      <p class="ui-pdp-description__content">Hermoso departamento luminoso.</p>
      <tr class="andes-table__row"><th>Gastos comunes</th><td>125.000 CLP</td></tr>
      <tr class="andes-table__row"><th>Admite mascotas</th><td>Sí</td></tr>
      <script>var geo = {"latitude": -33.4539, "longitude": -70.6041};</script>
      <img src="https://http2.mlstatic.com/D_NQ_NP_2X_12345-MLC999_112026-F.webp" />
      <img src="https://http2.mlstatic.com/D_NQ_NP_2X_67890-MLC999_112026-F.webp" />
    </body></html>
    """
    enriched = parse_pi_detail_html(pi_detail_html, pi_items[0])
    assert enriched.lat == -33.4539
    assert enriched.lon == -70.6041
    assert enriched.ggcc_raw == "125.000 CLP"
    assert "Admite mascotas: Sí." in enriched.descripcion
    assert len(enriched.fotos) == 2


def test_portable_map_embeds_without_duplicate_urls_or_discards(tmp_path: Path):
    import json
    import re
    from PIL import Image

    cfg = _load_cfg()
    stations = load_metro_stations(ROOT / "data" / "estaciones_metro.geojson")
    raw = RawListing(
        fuente="Toctoc",
        url="https://ejemplo.local/p1",
        titulo="2D 2B Ñuñoa",
        descripcion="Acepta gato, estacionamiento.",
        comuna="Ñuñoa",
        direccion="Av. Irarrázaval 3420",
        lat=-33.4538,
        lon=-70.6042,
        arriendo_raw="$550.000",
        ggcc_raw="$130.000",
        dormitorios=2,
        estacionamiento=1,
        fotos=["https://remota.ejemplo/f1.jpg", "https://remota.ejemplo/f2.jpg"],
    )
    proc = enrich_metro_connectivity(normalize_listing(raw, 38500.0, cfg), stations, cfg)

    local_img = tmp_path / "local_01.jpg"
    Image.new("RGB", (900, 600), (20, 120, 160)).save(local_img, format="JPEG")
    proc.fotos_locales = [str(local_img)]

    # Cuando hay fotos_locales válidas, no debe duplicar ni anexar URLs remotas
    resolved = _resolve_photo_sources(proc, tmp_path, embed_photos=True, max_embed_width=560)
    assert len(resolved) == 1
    assert resolved[0].startswith("data:image/jpeg;base64,")
    assert all("remota.ejemplo" not in u for u in resolved)

    # Modo portable end-to-end en demo
    cfg["rutas"]["estaciones_geojson"] = str(ROOT / "data" / "estaciones_metro.geojson")
    cfg["rutas"]["paraderos_geojson"] = str(ROOT / "data" / "paraderos_red.geojson")
    cfg["rutas"]["demo_listings"] = str(ROOT / "data" / "demo_listings.json")
    cfg["rutas"]["uf_cache"] = str(tmp_path / "uf_cache.json")
    cfg["rutas"]["demo_db_path"] = str(tmp_path / "demo.db")
    cfg["rutas"]["demo_media_dir"] = str(tmp_path / "demo_media")
    cfg["rutas"]["inbox_fotos_dir"] = str(tmp_path / "inbox_fotos")
    cfg["rutas"]["demo_outputs_dir"] = str(tmp_path / "outputs_demo")

    tmp_cfg = tmp_path / "config.yaml"
    tmp_cfg.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")

    summary = run_pipeline(config_path=tmp_cfg, demo=True, offline=True, portable=True)
    assert "mapa_compartible" in summary
    portable_file = Path(summary["mapa_compartible"])
    assert portable_file.exists()

    html = portable_file.read_text(encoding="utf-8")
    assert "data:image/jpeg;base64," in html
    assert "Descartados (referencia)" not in html
    m = re.search(r"window\.DEPTO_GALLERIES\s*=\s*(\{.*?\});", html, re.S)
    assert m is not None
    galleries = json.loads(m.group(1))
    assert len(galleries) == summary["activos"]
    for g in galleries.values():
        assert all(p.startswith("data:image/") and "../" not in p for p in g["photos"])


def test_casa_profile_scoring_dedup_separation_and_geoportal_export(tmp_path: Path):
    import json

    cfg = _load_cfg()
    stations = load_metro_stations(ROOT / "data" / "estaciones_metro.geojson")
    bus_stops = load_bus_stops(ROOT / "data" / "paraderos_red.geojson")
    db_file = tmp_path / "multi.db"
    conn = connect_db(db_file)

    raw_depto = RawListing(
        fuente="Toctoc",
        url="https://ejemplo.local/depto-1",
        titulo="Depto 2D 2B Irarrázaval 3420",
        descripcion="Acepta gato, estacionamiento.",
        comuna="Ñuñoa",
        direccion="Av. Irarrázaval 3420",
        lat=-33.4538,
        lon=-70.6042,
        arriendo_raw="$640.000",
        ggcc_raw="$130.000",  # 770k -> excede techo 740k de departamento
        m2_utiles=60,
        dormitorios=2,
        banos=2,
        estacionamiento=1,
        tipo_propiedad="departamento",
    )
    raw_casa = RawListing(
        fuente="Toctoc",
        url="https://ejemplo.local/casa-1",
        titulo="Casa 2D 2B Irarrázaval 3420",
        descripcion="Casa con patio y estacionamiento, acepta gato.",
        comuna="Ñuñoa",
        direccion="Av. Irarrázaval 3420",
        lat=-33.4538,
        lon=-70.6042,
        arriendo_raw="$780.000",  # <= 800k objetivo de casa, GGCC 0
        ggcc_raw=None,
        m2_utiles=60,
        dormitorios=2,
        banos=2,
        estacionamiento=1,
        tipo_propiedad="casa",
        fotos=["https://d1cfu8v5n1wsm.cloudfront.net/toctoc/casa1.jpg"],
    )

    p_depto = enrich_metro_connectivity(normalize_listing(raw_depto, 38500.0, cfg), stations, cfg, bus_stops=bus_stops)
    p_casa = enrich_metro_connectivity(normalize_listing(raw_casa, 38500.0, cfg), stations, cfg, bus_stops=bus_stops)

    s_depto, b_depto, r_depto = score_listing(p_depto, cfg)
    s_casa, b_casa, r_casa = score_listing(p_casa, cfg)
    assert s_depto == 0.0 and b_depto == "Excedido" and r_depto is not None
    assert p_casa.ggcc_clp == 0 and p_casa.ggcc_estimado is False
    assert s_casa > 60.0 and b_casa == "Dentro" and r_casa is None

    # No deben colisionar en deduplicación aunque compartan dirección/coordenadas
    upsert_listings(conn, [p_depto, p_casa], today_str="2026-12-01")
    loaded = load_all_listings(conn)
    assert len(loaded) == 2
    assert {x.tipo_propiedad for x in loaded} == {"departamento", "casa"}
    conn.close()

    prop_path = tmp_path / "propiedades.geojson"
    meta_path = tmp_path / "meta.json"
    bundle_path = tmp_path / "bundle_data.js"
    export_geoportal_data(
        loaded,
        stations=stations,
        bus_stops=bus_stops,
        config=cfg,
        uf_value=38500.0,
        propiedades_path=prop_path,
        meta_path=meta_path,
        bundle_js_path=bundle_path,
    )
    assert prop_path.exists() and meta_path.exists() and bundle_path.exists()
    prop_fc = json.loads(prop_path.read_text(encoding="utf-8"))
    assert len(prop_fc["features"]) == 1
    assert prop_fc["features"][0]["properties"]["tipo_propiedad"] == "casa"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["conteos_por_tipo"]["casa"] == 1
    assert "window.GEOPORTAL_DATA" in bundle_path.read_text(encoding="utf-8")
