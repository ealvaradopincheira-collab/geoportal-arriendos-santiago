"""Generador de mapa interactivo HTML (Folium/Leaflet) con fotos, paraderos Red y destinos."""

from __future__ import annotations

from html import escape
import json
import os
from pathlib import Path
from typing import Any, Iterable

import folium

from ..geo_metro import BusStop, MetroStation
from ..media_cache import encode_image_to_data_uri
from ..models import ProcessedListing

_TIER_COLORS = {
    1: "#14B8A6",  # Teal claro
    2: "#38BDF8",  # Celeste vivo
    3: "#94A3B8",  # Gris claro
}


def _fmt_clp(value: int) -> str:
    return f"${value:,}".replace(",", ".")


def _score_color(item: ProcessedListing) -> str:
    if item.motivo_descarte is not None:
        return "#94A3B8"
    if item.score >= 80:
        return "#16A34A"
    if item.score >= 65:
        return "#2563EB"
    return "#D97706"


def _resolve_photo_sources(
    item: ProcessedListing,
    html_dir: Path,
    embed_photos: bool,
    max_embed_width: int | None = None,
    embed_quality: int = 72,
) -> list[str]:
    """Resuelve fotos locales (sin duplicar remotas) o URLs remotas como fallback."""
    sources: list[str] = []
    seen: set[str] = set()

    for local_path in item.fotos_locales:
        p = Path(local_path)
        if not p.exists():
            continue
        if embed_photos:
            uri = encode_image_to_data_uri(p, max_width=max_embed_width, quality=embed_quality)
            if uri and uri not in seen:
                seen.add(uri)
                sources.append(uri)
        else:
            rel = os.path.relpath(str(p.resolve()), start=str(html_dir.resolve())).replace("\\", "/")
            if rel not in seen:
                seen.add(rel)
                sources.append(rel)

    if sources:
        return sources

    for remote_url in item.fotos:
        u = str(remote_url or "").strip()
        if u and u not in seen:
            seen.add(u)
            sources.append(u)

    return sources


def export_map_html(
    listings: Iterable[ProcessedListing],
    stations: list[MetroStation],
    output_path: str | Path,
    config: dict[str, Any],
    bus_stops: list[BusStop] | None = None,
    embed_photos: bool = False,
    portable: bool = False,
) -> Path:
    """Genera mapa HTML interactivo con capas satelital/hybrid, fotos y locomoción."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    if portable:
        embed_photos = True
        max_embed_width: int | None = 560
        embed_quality = 68
    else:
        max_embed_width = None
        embed_quality = 72

    factor_peatonal = float(config.get("factor_peatonal", 1.25))
    radio_ideal_walk = float(config.get("radio_metro_ideal_m", 800))
    radio_max_walk = float(config.get("radio_metro_max_m", 1050))
    geo_ideal_m = radio_ideal_walk / factor_peatonal
    geo_max_m = radio_max_walk / factor_peatonal

    m = folium.Map(
        location=[-33.4510, -70.6020],
        zoom_start=13,
        tiles=None,
        control_scale=True,
    )

    folium.TileLayer(
        tiles="https://mt1.google.com/vt/lyrs=y&x={x}&y={y}&z={z}",
        attr="&copy; Google Maps",
        name="Google Hybrid (Satelital + Calles)",
        max_zoom=20,
        show=True,
    ).add_to(m)
    folium.TileLayer(
        tiles="https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}",
        attr="&copy; Google Maps",
        name="Google Satelital",
        max_zoom=20,
        show=False,
    ).add_to(m)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri — World Imagery",
        name="Esri Satelital (World Imagery)",
        max_zoom=19,
        show=False,
    ).add_to(m)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri — World Street Map",
        name="Esri Calles",
        max_zoom=19,
        show=False,
    ).add_to(m)

    fg_radios = folium.FeatureGroup(name=f"Radios Metro ({int(radio_ideal_walk)}m / {int(radio_max_walk)}m caminables)")
    fg_metro = folium.FeatureGroup(name="Estaciones Metro (Tier Guardia Vieja + Pepe Vila)")
    fg_buses = folium.FeatureGroup(name="Paraderos Red (Guardia Vieja / Pepe Vila)")
    fg_trabajos = folium.FeatureGroup(name="Destinos Laborales (Guardia Vieja / Pepe Vila)")
    fg_activos = folium.FeatureGroup(name="Departamentos Candidatos")
    fg_descartados = folium.FeatureGroup(name="Descartados (referencia)", show=False)

    for st in stations:
        color = _TIER_COLORS.get(st.tier, "#94A3B8")
        if st.tier in (1, 2):
            folium.Circle(
                location=[st.lat, st.lon],
                radius=geo_max_m,
                color=color,
                weight=1.3,
                dash_array="4",
                fill=True,
                fill_opacity=0.06,
            ).add_to(fg_radios)
            folium.Circle(
                location=[st.lat, st.lon],
                radius=geo_ideal_m,
                color=color,
                weight=1.8,
                fill=True,
                fill_opacity=0.10,
            ).add_to(fg_radios)

        popup_st = (
            f"<b>Metro {escape(st.nombre)}</b> ({escape(st.lineas)})<br>"
            f"Tier {st.tier} · {escape(st.comuna)}<br>"
            f"A Guardia Vieja (Prov): ~{st.minutos_providencia} min<br>"
            f"A Pepe Vila (La Reina): ~{st.minutos_la_reina} min"
        )
        folium.CircleMarker(
            location=[st.lat, st.lon],
            radius=8 if st.tier == 1 else 6,
            color="#FFFFFF",
            weight=1.8,
            fill=True,
            fill_color=color,
            fill_opacity=0.95,
            popup=folium.Popup(popup_st, max_width=260),
            tooltip=f"Metro {st.nombre} (Tier {st.tier})",
        ).add_to(fg_metro)

    for stop in (bus_stops or []):
        popup_bus = (
            f"<b>Paradero Red: {escape(stop.nombre)}</b><br>"
            f"<b>Eje:</b> {escape(stop.eje)} ({escape(stop.comuna)})<br>"
            f"<b>Recorridos:</b> {escape(stop.recorridos)}<br>"
            f"<b>Conecta con:</b> {escape(stop.destinos)}"
        )
        folium.CircleMarker(
            location=[stop.lat, stop.lon],
            radius=5,
            color="#FFFFFF",
            weight=1.5,
            fill=True,
            fill_color="#F97316",
            fill_opacity=0.95,
            popup=folium.Popup(popup_bus, max_width=280),
            tooltip=f"Bus Red {stop.nombre} · {stop.recorridos}",
        ).add_to(fg_buses)

    for dest in config.get("destinos_trabajo", []):
        d_lat = dest.get("lat")
        d_lon = dest.get("lon")
        if d_lat is None or d_lon is None:
            continue
        d_name = str(dest.get("nombre") or "Destino Laboral")
        d_metro = str(dest.get("metro_ref") or "")
        popup_dest = (
            f"<b>{escape(d_name)}</b><br>"
            f"<b>Referencia Metro:</b> {escape(d_metro)}"
        )
        folium.CircleMarker(
            location=[float(d_lat), float(d_lon)],
            radius=9,
            color="#FFFFFF",
            weight=2.0,
            fill=True,
            fill_color="#C026D3",
            fill_opacity=0.95,
            popup=folium.Popup(popup_dest, max_width=260),
            tooltip=d_name,
        ).add_to(fg_trabajos)

    galleries_payload: dict[str, dict[str, Any]] = {}

    for item in listings:
        if item.lat is None or item.lon is None:
            continue
        if portable and item.motivo_descarte is not None:
            continue

        photos = _resolve_photo_sources(
            item,
            out.parent,
            embed_photos=embed_photos,
            max_embed_width=max_embed_width,
            embed_quality=embed_quality,
        )
        safe_id = escape(item.id_unico)
        galleries_payload[item.id_unico] = {
            "titulo": f"[{item.score:.1f}] {item.direccion or item.titulo} ({_fmt_clp(item.costo_total_clp)})",
            "photos": photos,
        }

        if photos:
            first_src = escape(photos[0])
            nav_controls = ""
            if len(photos) > 1:
                nav_controls = (
                    f"<button type='button' class='depto-nav depto-prev' onclick='window.deptoSlide(\"{safe_id}\",-1)'>&#8249;</button>"
                    f"<button type='button' class='depto-nav depto-next' onclick='window.deptoSlide(\"{safe_id}\",1)'>&#8250;</button>"
                )
            gallery_html = (
                f"<div class='depto-gal' id='gal-{safe_id}'>"
                f"<img id='img-{safe_id}' src='{first_src}' data-idx='0' loading='lazy' referrerpolicy='no-referrer' "
                f"onclick='window.deptoOpenLightbox(\"{safe_id}\", parseInt(this.dataset.idx||\"0\",10))' "
                f"onerror='this.style.display=\"none\";this.nextElementSibling.style.display=\"flex\";' />"
                f"<div class='depto-fallback' style='display:none;'>Imagen no disponible en línea</div>"
                f"{nav_controls}"
                f"<span class='depto-counter' id='cnt-{safe_id}'>1 / {len(photos)} · Ampliar</span>"
                f"</div>"
            )
        else:
            gallery_html = (
                f"<div class='depto-nophoto'>"
                f"Sin fotos cargadas — guarda imágenes en <code>inbox/fotos/{safe_id}/</code> o abre el aviso"
                f"</div>"
            )

        color = _score_color(item)
        ggcc_tag = " (est.)" if item.ggcc_estimado else ""
        mallas_tag = "Sí" if item.mallas_detectadas else "No indicada"
        bus_txt = (
            f"{escape(item.paradero_cercano)} ({int(round(item.dist_paradero_m))} m) · {escape(item.recorridos_bus)}"
            if item.paradero_cercano and item.dist_paradero_m is not None
            else "Sin paradero en catálogo"
        )
        tiempos_txt = ""
        if item.minutos_providencia is not None and item.minutos_la_reina is not None:
            tiempos_txt = f" · Guardia Vieja ~{item.minutos_providencia}m / Pepe Vila ~{item.minutos_la_reina}m"

        popup_html = (
            f"<div style='font-family:Segoe UI,Arial,sans-serif;font-size:12px;width:320px;'>"
            f"{gallery_html}"
            f"<b>[{item.score:.1f}] {escape(item.titulo)}</b><br>"
            f"<b>Total:</b> {_fmt_clp(item.costo_total_clp)} CLP "
            f"(Arr {_fmt_clp(item.arriendo_clp)} + GGCC {_fmt_clp(item.ggcc_clp)}{ggcc_tag})<br>"
            f"<b>Ubicación:</b> {escape(item.direccion)}, {escape(item.comuna)}<br>"
            f"<b>Metro:</b> {escape(item.estacion_cercana)} ({escape(item.lineas_metro)}) · "
            f"{item.dist_caminable_m or '-'} m (~{item.minutos_caminata or '-'} min){tiempos_txt}<br>"
            f"<b>Locomoción Red:</b> {bus_txt}<br>"
            f"<b>Gato:</b> {escape(item.estado_gato)} | <b>Mallas:</b> {mallas_tag}<br>"
            f"<b>Banda:</b> {escape(item.categoria_presupuesto)}"
            + (f"<br><b>Descarte:</b> {escape(item.motivo_descarte)}" if item.motivo_descarte else "")
            + f"<br><a href='{escape(item.url)}' target='_blank' rel='noopener'>Abrir aviso en {escape(item.fuente)}</a>"
            f"</div>"
        )

        marker = folium.CircleMarker(
            location=[item.lat, item.lon],
            radius=9 if item.motivo_descarte is None else 5,
            color="#FFFFFF",
            weight=1.5,
            fill=True,
            fill_color=color,
            fill_opacity=0.92,
            popup=folium.Popup(popup_html, max_width=360),
            tooltip=f"[{item.score:.1f}] {_fmt_clp(item.costo_total_clp)} · {item.direccion} ({len(photos)} fotos)",
        )
        if item.motivo_descarte is None:
            marker.add_to(fg_activos)
        else:
            marker.add_to(fg_descartados)

    fg_radios.add_to(m)
    fg_metro.add_to(m)
    fg_buses.add_to(m)
    fg_trabajos.add_to(m)
    fg_activos.add_to(m)
    if not portable:
        fg_descartados.add_to(m)
    folium.LayerControl(collapsed=portable).add_to(m)

    legend_html = f"""
    <div id="depto-legend" style="position: fixed; bottom: 24px; left: 24px; z-index: 9999; background: rgba(255,255,255,0.94);
                border: 1px solid #CBD5E1; border-radius: 6px; padding: 10px 12px;
                font-family: Segoe UI, Arial, sans-serif; font-size: 12px; box-shadow: 0 2px 6px rgba(0,0,0,0.20);">
      <b>Leyenda Búsqueda Depto</b><br>
      <span style="color:#16A34A;">●</span> Candidato Score ≥ 80<br>
      <span style="color:#2563EB;">●</span> Candidato Score 65–79<br>
      <span style="color:#D97706;">●</span> Candidato Score &lt; 65<br>
      <span style="color:#14B8A6;">●</span> Metro Tier 1 · <span style="color:#38BDF8;">●</span> Tier 2 · <span style="color:#94A3B8;">●</span> Tier 3<br>
      <span style="color:#F97316;">●</span> Paradero Red compatible<br>
      <span style="color:#C026D3;">●</span> Trabajos (Guardia Vieja / Pepe Vila)<br>
      <small>Anillos: {int(radio_ideal_walk)}m / {int(radio_max_walk)}m caminables (factor {factor_peatonal}x).</small>
    </div>
    """

    gallery_json = json.dumps(galleries_payload, ensure_ascii=False).replace("</", "<\\/")
    lightbox_block = f"""
    <style>
      .depto-gal {{ position: relative; width: 100%; height: 170px; margin-bottom: 8px; border-radius: 6px; overflow: hidden; background: #0f172a; }}
      .depto-gal img {{ width: 100%; height: 100%; object-fit: cover; cursor: zoom-in; display: block; }}
      .depto-fallback, .depto-nophoto {{
        display: flex; align-items: center; justify-content: center; text-align: center;
        background: #f1f5f9; color: #475569; border: 1px dashed #cbd5e1; border-radius: 6px;
        font-size: 11px; padding: 8px; margin-bottom: 8px; height: 70px;
      }}
      .depto-gal .depto-fallback {{ height: 100%; margin-bottom: 0; border: none; }}
      .depto-nav {{
        position: absolute; top: 50%; transform: translateY(-50%);
        background: rgba(15,23,42,0.72); color: #fff; border: none; border-radius: 50%;
        width: 28px; height: 28px; font-size: 18px; line-height: 26px; cursor: pointer; z-index: 3;
      }}
      .depto-prev {{ left: 6px; }}
      .depto-next {{ right: 6px; }}
      .depto-counter {{
        position: absolute; bottom: 6px; right: 6px; background: rgba(15,23,42,0.75);
        color: #fff; font-size: 11px; padding: 2px 7px; border-radius: 10px; pointer-events: none;
      }}
      #depto-lightbox {{
        display: none; position: fixed; inset: 0; z-index: 20000;
        background: rgba(15,23,42,0.92); align-items: center; justify-content: center; flex-direction: column;
        font-family: Segoe UI, Arial, sans-serif; color: #f8fafc; padding: 20px;
      }}
      #depto-lightbox.open {{ display: flex; }}
      #depto-lb-header {{ width: min(920px, 92vw); display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }}
      #depto-lb-title {{ font-weight: 600; font-size: 15px; }}
      #depto-lb-close {{ background: transparent; border: none; color: #fff; font-size: 28px; cursor: pointer; line-height: 1; }}
      #depto-lb-stage {{ position: relative; display: flex; align-items: center; justify-content: center; max-width: 92vw; max-height: 80vh; }}
      #depto-lb-img {{ max-width: 88vw; max-height: 78vh; border-radius: 8px; box-shadow: 0 10px 30px rgba(0,0,0,0.45); }}
      .depto-lb-btn {{
        position: fixed; top: 50%; transform: translateY(-50%);
        background: rgba(255,255,255,0.18); color: #fff; border: none; border-radius: 50%;
        width: 42px; height: 42px; font-size: 26px; cursor: pointer;
      }}
      #depto-lb-prev {{ left: 18px; }}
      #depto-lb-next {{ right: 18px; }}
      #depto-lb-count {{ margin-top: 8px; font-size: 13px; color: #cbd5e1; }}
      @media (max-width: 640px) {{
        #depto-legend {{ bottom: 10px !important; left: 10px !important; font-size: 10px !important; padding: 7px 9px !important; max-width: 72vw; }}
        .leaflet-popup-content {{ width: 260px !important; margin: 10px !important; }}
        .leaflet-popup-content > div {{ width: 260px !important; }}
        .depto-gal {{ height: 145px; }}
      }}
    </style>
    <div id="depto-lightbox" onclick="if(event.target===this) window.deptoCloseLightbox();">
      <div id="depto-lb-header">
        <div id="depto-lb-title"></div>
        <button id="depto-lb-close" type="button" onclick="window.deptoCloseLightbox()">&times;</button>
      </div>
      <div id="depto-lb-stage">
        <button id="depto-lb-prev" class="depto-lb-btn" type="button" onclick="window.deptoLbStep(-1)">&#8249;</button>
        <img id="depto-lb-img" src="" referrerpolicy="no-referrer" alt="Foto departamento" />
        <button id="depto-lb-next" class="depto-lb-btn" type="button" onclick="window.deptoLbStep(1)">&#8250;</button>
      </div>
      <div id="depto-lb-count"></div>
    </div>
    <script>
      window.DEPTO_GALLERIES = {gallery_json};
      window._lbState = {{ id: null, idx: 0 }};

      window.deptoSlide = function(id, delta) {{
        var g = window.DEPTO_GALLERIES[id];
        if (!g || !g.photos || g.photos.length === 0) return;
        var img = document.getElementById("img-" + id);
        var cnt = document.getElementById("cnt-" + id);
        if (!img) return;
        var cur = parseInt(img.dataset.idx || "0", 10);
        var next = (cur + delta + g.photos.length) % g.photos.length;
        img.dataset.idx = String(next);
        img.style.display = "block";
        if (img.nextElementSibling) img.nextElementSibling.style.display = "none";
        img.src = g.photos[next];
        if (cnt) cnt.textContent = (next + 1) + " / " + g.photos.length + " · Ampliar";
      }};

      window.deptoOpenLightbox = function(id, idx) {{
        var g = window.DEPTO_GALLERIES[id];
        if (!g || !g.photos || g.photos.length === 0) return;
        window._lbState = {{ id: id, idx: idx || 0 }};
        window._deptoRenderLightbox();
        document.getElementById("depto-lightbox").classList.add("open");
      }};

      window.deptoCloseLightbox = function() {{
        document.getElementById("depto-lightbox").classList.remove("open");
      }};

      window.deptoLbStep = function(delta) {{
        var st = window._lbState;
        var g = window.DEPTO_GALLERIES[st.id];
        if (!g || !g.photos || g.photos.length === 0) return;
        st.idx = (st.idx + delta + g.photos.length) % g.photos.length;
        window._deptoRenderLightbox();
      }};

      window._deptoRenderLightbox = function() {{
        var st = window._lbState;
        var g = window.DEPTO_GALLERIES[st.id];
        if (!g) return;
        document.getElementById("depto-lb-title").textContent = g.titulo || "";
        document.getElementById("depto-lb-img").src = g.photos[st.idx];
        document.getElementById("depto-lb-count").textContent = (st.idx + 1) + " / " + g.photos.length;
        var showNav = g.photos.length > 1 ? "block" : "none";
        document.getElementById("depto-lb-prev").style.display = showNav;
        document.getElementById("depto-lb-next").style.display = showNav;
      }};

      document.addEventListener("keydown", function(ev) {{
        var lb = document.getElementById("depto-lightbox");
        if (!lb || !lb.classList.contains("open")) return;
        if (ev.key === "Escape") window.deptoCloseLightbox();
        else if (ev.key === "ArrowLeft") window.deptoLbStep(-1);
        else if (ev.key === "ArrowRight") window.deptoLbStep(1);
      }});
    </script>
    """

    m.get_root().html.add_child(folium.Element(legend_html))
    m.get_root().html.add_child(folium.Element(lightbox_block))
    m.save(str(out))
    return out
