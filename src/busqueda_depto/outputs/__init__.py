"""Generadores de entregables: Excel CRM, Mapa HTML, Geoportal WebGIS y Reporte diario."""

from .daily_report import generate_daily_report
from .excel_crm import export_excel_crm
from .geoportal_export import export_geoportal_data
from .map_html import export_map_html

__all__ = [
    "export_excel_crm",
    "export_geoportal_data",
    "export_map_html",
    "generate_daily_report",
]
