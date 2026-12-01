"""Generador de planilla seguimiento_deptos.xlsx preservando notas manuales."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from ..models import ProcessedListing

MANUAL_COLUMNS = [
    "Estado_Contacto",
    "Confirma_Gato_Mallas",
    "GGCC_Reales_Confirmados",
    "Fecha_Visita",
    "Notas_Visita",
]

_HEADER_FILL = PatternFill(start_color="1E3A5A", end_color="1E3A5A", fill_type="solid")
_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_LINK_FONT = Font(name="Calibri", size=10, color="0E7490", underline="single")
_BODY_FONT = Font(name="Calibri", size=10, color="1E293B")
_BAND_FILLS = {
    "Dentro": PatternFill(start_color="ECFDF5", end_color="ECFDF5", fill_type="solid"),
    "Negociable": PatternFill(start_color="FFFBEB", end_color="FFFBEB", fill_type="solid"),
    "Excedido": PatternFill(start_color="FEF2F2", end_color="FEF2F2", fill_type="solid"),
}


def _load_existing_manual_notes(excel_path: Path) -> dict[str, dict[str, object]]:
    """Lee notas manuales previas de Seguimiento_Visitas indexadas por ID y URL."""
    saved: dict[str, dict[str, object]] = {}
    if not excel_path.exists():
        return saved

    try:
        wb = load_workbook(excel_path, data_only=False)
    except Exception:
        return saved

    if "Seguimiento_Visitas" not in wb.sheetnames:
        return saved

    ws = wb["Seguimiento_Visitas"]
    headers = [ws.cell(row=1, column=col).value for col in range(1, ws.max_column + 1)]
    col_idx = {str(h): idx + 1 for idx, h in enumerate(headers) if h is not None}

    id_col = col_idx.get("ID")
    url_col = col_idx.get("URL")
    if not id_col and not url_col:
        return saved

    for row in range(2, ws.max_row + 1):
        row_id = str(ws.cell(row=row, column=id_col).value or "").strip() if id_col else ""
        row_url = str(ws.cell(row=row, column=url_col).value or "").strip() if url_col else ""
        if not row_id and not row_url:
            continue

        notes: dict[str, object] = {}
        has_content = False
        for col_name in MANUAL_COLUMNS:
            c_idx = col_idx.get(col_name)
            val = ws.cell(row=row, column=c_idx).value if c_idx else None
            notes[col_name] = val
            if val not in (None, ""):
                has_content = True

        if has_content:
            if row_id:
                saved[f"id:{row_id}"] = notes
            if row_url:
                saved[f"url:{row_url}"] = notes

    return saved


def _style_sheet(ws, currency_cols: set[int], link_col: int | None = None) -> None:
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    for col in range(1, ws.max_column + 1):
        cell = ws.cell(row=1, column=col)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for row in range(2, ws.max_row + 1):
        for col in range(1, ws.max_column + 1):
            c = ws.cell(row=row, column=col)
            c.font = _BODY_FONT
            c.alignment = Alignment(vertical="center")
            if col in currency_cols and isinstance(c.value, (int, float)):
                c.number_format = "$#,##0"
            if link_col and col == link_col and isinstance(c.value, str) and c.value.startswith(("http://", "https://")):
                c.hyperlink = c.value
                c.font = _LINK_FONT

    for col in range(1, ws.max_column + 1):
        letter = get_column_letter(col)
        max_len = 0
        for row in range(1, ws.max_row + 1):
            val = ws.cell(row=row, column=col).value
            length = len(str(val or ""))
            if length > max_len:
                max_len = length
        ws.column_dimensions[letter].width = min(max(max_len + 3, 12), 48)


def export_excel_crm(
    listings: Iterable[ProcessedListing],
    output_path: str | Path,
) -> Path:
    """Genera seguimiento_deptos.xlsx con 3 hojas y preservación de columnas manuales."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    preserved = _load_existing_manual_notes(out)

    all_items = list(listings)
    activos = sorted(
        [x for x in all_items if x.motivo_descarte is None],
        key=lambda x: (-x.score, x.costo_total_clp),
    )
    descartados = sorted(
        [x for x in all_items if x.motivo_descarte is not None],
        key=lambda x: (x.costo_total_clp, x.titulo),
    )

    wb = Workbook()

    # Hoja 1: Top_Candidatos
    ws1 = wb.active
    ws1.title = "Top_Candidatos"
    headers_top = [
        "ID", "Tipo", "Score", "Banda", "Fuente", "Comuna", "Direccion", "Titulo",
        "Arriendo_CLP", "GGCC_CLP", "GGCC_Est", "Costo_Total_CLP",
        "m2", "Dorm", "Banos", "Estac", "Bodega", "Lavadora",
        "Gato", "Mallas", "Metro_Cercano", "Tier", "Dist_Caminable_m",
        "Min_Caminata", "Min_Providencia", "Min_La_Reina",
        "Paradero_Red", "Recorridos_Bus", "Dist_Paradero_m",
        "N_Fotos", "Foto_Principal", "Dias_Pub",
        "Baja_Precio_CLP", "Dueno_Directo", "Fuentes_Detectadas", "URL",
    ]
    ws1.append(headers_top)
    for item in activos:
        foto_principal = (item.fotos_locales[0] if item.fotos_locales else (item.fotos[0] if item.fotos else ""))
        n_fotos = len(item.fotos_locales) if item.fotos_locales else len(item.fotos)
        ws1.append([
            item.id_unico, item.tipo_propiedad.capitalize(), item.score, item.categoria_presupuesto, item.fuente,
            item.comuna, item.direccion, item.titulo,
            item.arriendo_clp, item.ggcc_clp, "Sí" if item.ggcc_estimado else "No",
            item.costo_total_clp, item.m2_utiles, item.dormitorios, item.banos,
            item.estacionamiento, "Sí" if item.bodega else "No",
            "Sí" if item.conexion_lavadora else "No",
            item.estado_gato, "Sí" if item.mallas_detectadas else "No",
            f"{item.estacion_cercana} ({item.lineas_metro})" if item.estacion_cercana else "",
            item.tier_metro, item.dist_caminable_m, item.minutos_caminata,
            item.minutos_providencia, item.minutos_la_reina,
            item.paradero_cercano, item.recorridos_bus, item.dist_paradero_m,
            n_fotos, foto_principal,
            item.dias_publicado, item.baja_precio_clp,
            "Sí" if item.dueno_directo else "No",
            len(item.fuentes_alternativas) or 1,
            item.url,
        ])
        fill = _BAND_FILLS.get(item.categoria_presupuesto)
        if fill:
            ws1.cell(row=ws1.max_row, column=4).fill = fill
    _style_sheet(ws1, currency_cols={9, 10, 12, 33}, link_col=36)

    # Hoja 2: Seguimiento_Visitas
    ws2 = wb.create_sheet("Seguimiento_Visitas")
    headers_seg = [
        "ID", "Score", "Comuna", "Direccion", "Costo_Total_CLP", "Metro_Cercano",
        "Gato", "URL", *MANUAL_COLUMNS,
    ]
    ws2.append(headers_seg)
    for item in activos:
        prev = preserved.get(f"id:{item.id_unico}") or preserved.get(f"url:{item.url}") or {}
        ws2.append([
            item.id_unico, item.score, item.comuna, item.direccion,
            item.costo_total_clp, item.estacion_cercana, item.estado_gato, item.url,
            prev.get("Estado_Contacto") or ("Nuevo" if item.es_nuevo else "Pendiente"),
            prev.get("Confirma_Gato_Mallas") or ("Mallas OK" if item.mallas_detectadas else ""),
            prev.get("GGCC_Reales_Confirmados"),
            prev.get("Fecha_Visita"),
            prev.get("Notas_Visita"),
        ])
    _style_sheet(ws2, currency_cols={5, 11}, link_col=8)

    # Hoja 3: Historial_y_Descartados
    ws3 = wb.create_sheet("Historial_y_Descartados")
    headers_hist = [
        "ID", "Motivo_Descarte", "Banda", "Fuente", "Comuna", "Direccion",
        "Titulo", "Costo_Total_CLP", "Dorm", "Estac", "Gato",
        "Dist_Caminable_m", "Primera_Deteccion", "URL",
    ]
    ws3.append(headers_hist)
    for item in descartados:
        ws3.append([
            item.id_unico, item.motivo_descarte, item.categoria_presupuesto,
            item.fuente, item.comuna, item.direccion, item.titulo,
            item.costo_total_clp, item.dormitorios, item.estacionamiento,
            item.estado_gato, item.dist_caminable_m, item.primera_deteccion, item.url,
        ])
    _style_sheet(ws3, currency_cols={8}, link_col=14)

    wb.save(out)
    return out
