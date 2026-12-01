# Geoportal Arriendos — Santiago & Ñuñoa

Visor WebGIS escalable estilo **Geoportal IKAP** para monitorear arriendos reales en **Santiago Centro y Ñuñoa** desde **Portal Inmobiliario** y **Toctoc**, con conectividad hacia **Guardia Vieja (Providencia)** y **Pepe Vila (La Reina)**, cálculo automático de gastos comunes, política para gato, paraderos Red Movilidad y galerías de fotos con Lightbox.

## Perfiles Configurados (Escalables)

Cada perfil en `config.yaml` (`perfiles_busqueda`) define su propio presupuesto, tipo de propiedad, dormitorios mínimos, estacionamiento, GGCC por comuna y comunas objetivo:

| Perfil | Presupuesto Total Objetivo | Techo Negociable | Dormitorios / Estac. | Comunas |
|---|---:|---:|---|---|
| **Departamentos** (`departamento`) | \$700.000 CLP | \$740.000 CLP | ≥ 2D / ≥ 1 Estac. | Ñuñoa, Santiago |
| **Casas** (`casa`) | \$800.000 CLP | \$850.000 CLP | ≥ 2D / ≥ 1 Estac. | Ñuñoa, Santiago |

### Cómo agregar un nuevo perfil
Edita `config.yaml` bajo `perfiles_busqueda` (por ejemplo, añadiendo un nuevo tipo o ajustando montos/comunas) y vuelve a ejecutar `python run_pipeline.py`:
- El colector multi-perfil consulta los portales activos automáticamente.
- El exportador WebGIS regenera `data/propiedades.geojson`, `data/meta.json` y `data/bundle_data.js`.
- El visor `index.html` lee los nuevos registros y perfiles sin modificar HTML/JS.

## Estructura del Proyecto

- `index.html`, `css/style.css`, `js/app.js` — Visor WebGIS Leaflet (Dark Glassmorphism, capas independientes para Departamentos/Casas/Metro/Red/Trabajos, filtros en tiempo real, KPIs + gráfico `Chart.js`, Top 15 clicable y Lightbox).
- `data/estaciones_metro.geojson` — 20 estaciones de Metro (Tiers 1–3).
- `data/paraderos_red.geojson` — 18 paraderos Red Movilidad compatibles.
- `data/propiedades.geojson`, `data/meta.json`, `data/bundle_data.js` — Capas generadas para GitHub Pages y apertura local `file://`.
- `src/busqueda_depto/` — Pipeline Python (colectores en vivo + IMAP/EML + inbox manual, normalización, geo-conectividad, SQLite con deduplicación e historial, scoring y exportadores).

## Uso Local

```powershell
# Ejecutar búsqueda real (Departamentos + Casas) y actualizar el Geoportal + Excel + reporte
python run_pipeline.py

# Ejecutar suite de pruebas unitarias
pytest -v

# Generar mapa único HTML autocontenido con fotos base64 (outputs/mapa_compartible.html)
python run_pipeline.py --export-only --portable
```

## Subir a GitHub y Activar GitHub Pages

1. Crea un repositorio vacío en GitHub bajo `ealvaradopincheira-collab` (por ejemplo, `geoportal-arriendos-santiago`).
2. Conecta el remoto y sube la rama `main`:
   ```powershell
   git remote add origin https://github.com/ealvaradopincheira-collab/geoportal-arriendos-santiago.git
   git push -u origin main
   ```
3. En GitHub, abre **Settings → Pages → Build and deployment**:
   - **Source:** `Deploy from a branch`
   - **Branch:** `main` / `/ (root)`
4. En ~1 minuto el visor quedará publicado en `https://ealvaradopincheira-collab.github.io/geoportal-arriendos-santiago/`.
