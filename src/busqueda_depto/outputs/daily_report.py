"""Generador de reporte diario Markdown con Top nuevos, bajas de precio y plantilla."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Iterable

from ..models import ProcessedListing


def _fmt_clp(value: int) -> str:
    return f"${value:,}".replace(",", ".")


def generate_daily_report(
    listings: Iterable[ProcessedListing],
    output_path: str | Path,
    uf_value: float,
    is_demo: bool = False,
) -> Path:
    """Escribe reporte_diario.md en UTF-8."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    all_items = list(listings)
    activos = sorted(
        [x for x in all_items if x.motivo_descarte is None],
        key=lambda x: (-x.score, x.costo_total_clp),
    )
    descartados = [x for x in all_items if x.motivo_descarte is not None]
    nuevos_top = [x for x in activos if x.es_nuevo and x.score >= 75]
    bajas = [x for x in activos if x.baja_precio_clp > 0]
    negociables = [x for x in activos if x.categoria_presupuesto == "Negociable"]

    lines: list[str] = []
    title_suffix = " (MODO DEMO)" if is_demo else ""
    lines.append(f"# Reporte Diario de Búsqueda de Departamento{title_suffix}")
    lines.append("")
    lines.append(f"- **Fecha:** {date.today().isoformat()}")
    lines.append(f"- **UF aplicada:** {_fmt_clp(int(round(uf_value)))}")
    lines.append(f"- **Total consolidado (post-deduplicación):** {len(all_items)} avisos")
    lines.append(f"- **Candidatos activos:** {len(activos)} | **Descartados:** {len(descartados)}")
    lines.append("")

    lines.append("## 1. Top Candidatos Activos")
    lines.append("")
    if not activos:
        lines.append("_No hay candidatos activos en esta corrida._")
    else:
        lines.append("| Tipo | Score | Banda | Comuna | Dirección | Total (Arr + GGCC) | Metro | Paradero Red | Gato | Fotos | Fuente |")
        lines.append("|---|---:|---|---|---|---:|---|---|---|---:|---|")
        for x in activos[:15]:
            ggcc_note = " *(est.)*" if x.ggcc_estimado else ""
            metro_txt = (
                f"{x.estacion_cercana} ({int(round(x.dist_caminable_m))} m)"
                if x.estacion_cercana and x.dist_caminable_m is not None
                else "Por geocodificar"
            )
            bus_txt = (
                f"{x.paradero_cercano} ({int(round(x.dist_paradero_m))} m)"
                if x.paradero_cercano and x.dist_paradero_m is not None
                else "-"
            )
            n_fotos = len(x.fotos_locales) if x.fotos_locales else len(x.fotos)
            gato_txt = f"{x.estado_gato}{' + Mallas' if x.mallas_detectadas else ''}"
            tipo_txt = "Casa" if x.tipo_propiedad == "casa" else "Depto"
            lines.append(
                f"| {tipo_txt} | **{x.score:.1f}** | {x.categoria_presupuesto} | {x.comuna} | {x.direccion or x.titulo} | "
                f"{_fmt_clp(x.costo_total_clp)}{ggcc_note} | {metro_txt} | {bus_txt} | {gato_txt} | {n_fotos} | [{x.fuente}]({x.url}) |"
            )
    lines.append("")

    lines.append("## 2. Alertas Prioritarias (Nuevos con Score >= 75)")
    lines.append("")
    if not nuevos_top:
        lines.append("_Sin avisos nuevos con score >= 75 en esta corrida._")
    else:
        for x in nuevos_top:
            n_fotos = len(x.fotos_locales) if x.fotos_locales else len(x.fotos)
            lines.append(
                f"- **[{x.score:.1f}] {x.comuna} · {x.direccion or x.titulo}** — "
                f"{_fmt_clp(x.costo_total_clp)} totales · Metro {x.estacion_cercana} "
                f"({x.dist_caminable_m} m) · Bus {x.paradero_cercano or '-'} · Gato: {x.estado_gato} · "
                f"{n_fotos} fotos → [Ver aviso]({x.url})"
            )
    lines.append("")

    lines.append("## 3. Bajas de Precio Detectadas y Banda Negociable ($700.001 - $740.000)")
    lines.append("")
    if bajas:
        for x in bajas:
            lines.append(
                f"- **Baja de {_fmt_clp(x.baja_precio_clp)}:** {x.direccion or x.titulo} "
                f"(ahora {_fmt_clp(x.costo_total_clp)}) → [Ver aviso]({x.url})"
            )
    else:
        lines.append("- Sin bajas de precio registradas aún respecto a publicaciones previas.")

    if negociables:
        for x in negociables:
            lines.append(
                f"- **Negociable ({_fmt_clp(x.costo_total_clp)}):** {x.comuna} · {x.direccion or x.titulo} "
                f"({x.dias_publicado} días publicado) → [Ver aviso]({x.url})"
            )
    lines.append("")

    lines.append("## 4. Resumen de Descartes Automáticos")
    lines.append("")
    if not descartados:
        lines.append("_Sin avisos descartados._")
    else:
        for x in descartados:
            lines.append(f"- **{x.id_unico}** ({x.comuna} · {x.titulo}): {x.motivo_descarte}")
    lines.append("")

    lines.append("## 5. Plantilla de Primer Contacto (Listo para Copiar)")
    lines.append("")
    lines.append("```text")
    lines.append(
        "Hola, ¿cómo estás? Me interesa el departamento de 2 dormitorios con estacionamiento en [DIRECCIÓN].\n"
        "Tenemos renta líquida demostrable superior a 3x el arriendo, cotizaciones y carpeta lista para entrega inmediata.\n"
        "Quería confirmar 4 puntos antes de coordinar visita:\n"
        "1. ¿Sigue disponible y desde qué fecha?\n"
        "2. ¿Cuál fue el monto de los gastos comunes de los últimos 2-3 meses?\n"
        "3. Vivimos con 1 gato adulto de interior (muy tranquilo); instalaríamos malla protectora removible si no tiene. ¿El propietario y reglamento lo permiten?\n"
        "4. ¿El estacionamiento es subterráneo e individual?\n"
        "¡Muchas gracias!"
    )
    lines.append("```")
    lines.append("")

    out.write_text("\n".join(lines), encoding="utf-8")
    return out
