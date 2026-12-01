# Guía de Alertas, Configuración y Uso Diario

Este proyecto implementa un pipeline híbrido para buscar departamento en arriendo en **Santiago Centro y Ñuñoa** calibrado a tus parámetros:
- **Presupuesto total objetivo:** \$700.000 CLP (`Arriendo + GGCC`), con banda negociable hasta **\$740.000 CLP**.
- **Programa:** 2 dormitorios reales + 1 estacionamiento.
- **Mascota:** 1 gato (no descarta avisos sin mención; solo excluye prohibición explícita y bonifica mallas de seguridad).
- **Destinos laborales exactos:**
  - **Providencia:** **Guardia Vieja** (Metro Pedro de Valdivia L1 / Los Leones L1–L6; buses `103, 117`).
  - **La Reina:** **Pepe Vila** (Metro Fernando Castillo Velasco L3; eje directo Av. Irarrázaval → Av. Larraín `227, 403, 422, D02, D03`).
- **Conectividad:** Radio caminable objetivo **800 m** (máx. **1.050 m**, descarte > **1.400 m**) + capa de **18 paraderos Red Movilidad** compatibles con Guardia Vieja / Pepe Vila.

---

## 1. Configuración Exacta de Alertas en Portales

Activa alertas por correo con estos filtros para alimentar automáticamente el pipeline sin bloqueos anti-bot:

### Portal Inmobiliario (Mercado Libre)
- **Operación:** Arriendo · **Tipo:** Departamento
- **Comunas:** Ñuñoa, Santiago
- **Dormitorios:** 2 a 2 (o 2+) · **Estacionamientos:** 1+
- **Precio tope sugerido en filtro:** **\$640.000 CLP** (o 16,5 UF) para dejar margen a GGCC.
- **No activar el filtro "Admite mascotas":** en Chile más del 60% de los avisos aptos para gatos no marca esa casilla. El pipeline lo clasifica en 3 estados.
- **Frecuencia:** Inmediata / Diaria al correo.

### Toctoc
- **Comunas:** Ñuñoa, Santiago (enfocar en sectores cercanos a L3, L5, L6 y ejes Irarrázaval / Pedro de Valdivia / Santa Isabel).
- **Programa:** 2 dormitorios, 1+ estacionamiento, arriendo hasta \$640.000.
- Guardar búsqueda con alertas por correo.

### GoPlaceIt (Polígonos recomendados)
Dibuja 3 polígonos alrededor de los ejes de mejor conectividad hacia **Guardia Vieja + Pepe Vila** (hasta 800–1.050 m de estaciones):
1. **Polígono Ñuñoa Central (Tier 1–2):** Av. Irarrázaval entre Vicuña Mackenna y Pedro de Valdivia, subiendo hasta Bilbao / Sucre (buses `103, 117` directo a Guardia Vieja) y bajando hasta Guillermo Mann / Estadio Nacional.
2. **Polígono Plaza Egaña / Villa Frei (Tier 1–2):** Entorno de Chile España, Villa Frei, Plaza Egaña y Simón Bolívar (acceso directo a Pepe Vila por L3 o `403/227/422/D02`).
3. **Polígono Santiago Oriente (Tier 2–3):** Cuadrante Parque Bustamante – Santa Isabel – Vicuña Mackenna – Matta – Santa Rosa.

### Yapo.cl
- **Categoría:** Arriendo Departamentos · **Comunas:** Ñuñoa y Santiago.
- **Dormitorios:** 2 · **Precio:** hasta \$640.000.
- Clave en Yapo: captura mayor proporción de **trato directo con dueño** (sin comisión 50% + IVA y más flexible con gatos).

---

## 2. Conectar Alertas y Fotos al Pipeline

### Opción A: Gmail / Outlook vía IMAP (Automático)
Crea una etiqueta/regla en tu correo (ej. `AlertasDepto`) que agrupe los correos de `portalinmobiliario`, `toctoc`, `goplaceit` y `yapo`, y define variables de entorno (usando una **Contraseña de Aplicación** si tienes 2FA):

```powershell
$env:IMAP_HOST = "imap.gmail.com"
$env:IMAP_USER = "tu_correo@gmail.com"
$env:IMAP_PASSWORD = "tu_app_password"
$env:IMAP_FOLDER = "AlertasDepto"
```

El colector extrae también las imágenes de las alertas HTML (promoviendo miniaturas `mlstatic` a mayor resolución) y las almacena localmente en `data/media/<ID>/`.

### Opción B: Sin credenciales IMAP (Archivos `.eml` locales)
Descarga o arrastra los correos de alerta como `.eml` dentro de `inbox/emails/` y el pipeline los procesará automáticamente incluso en modo `--offline`.

### Opción C: Inbox Manual (`inbox/inbox_links.txt`) + Fotos Locales (`inbox/fotos/<ID>/`)
1. Pega links de Facebook Marketplace, WhatsApp o portales en `inbox/inbox_links.txt` (la 7ª columna de fotos es opcional):
   ```text
   https://ejemplo.cl/aviso/123 | $550.000 | $125.000 | Ñuñoa | Av. Irarrázaval 3200 | 2D 2B con estacionamiento, acepta gato | https://ejemplo.cl/f1.jpg;https://ejemplo.cl/f2.jpg
   ```
2. Si tienes capturas de WhatsApp o fotos tomadas en visita para un aviso con ID `ABC123`, guárdalas en `inbox/fotos/ABC123/` (`.jpg`, `.png`, `.webp`) y aparecerán automáticamente en el carrusel y Lightbox del mapa.

---

## 3. Comandos de Ejecución

Desde la carpeta `Proyectos/busqueda_depto`:

```powershell
# 1. Probar todo el flujo con datos y galería de demostración (no toca tu BD real)
python run_pipeline.py --demo --offline

# 2. Corrida diaria normal (IMAP + inbox manual + feeds + descarga caché de fotos + UF)
python run_pipeline.py

# 3. Corrida solo con datos locales (.eml + inbox_links.txt + CSV/JSON) sin red
python run_pipeline.py --offline

# 4. Generar mapa portable con todas las fotos embebidas en un solo HTML (ideal para compartir)
python run_pipeline.py --export-only --embed-photos
```

### Entregables generados en `outputs/`
1. **`seguimiento_deptos.xlsx`**: CRM con 3 hojas (`Top_Candidatos`, `Seguimiento_Visitas`, `Historial_y_Descartados`). Tus anotaciones en `Seguimiento_Visitas` (`Estado_Contacto`, `Confirma_Gato_Mallas`, `GGCC_Reales_Confirmados`, `Fecha_Visita`, `Notas_Visita`) **se conservan intactas** al re-ejecutar el pipeline.
2. **`mapa_candidatos.html`**: Mapa Leaflet satelital/hybrid (`Google Hybrid` por defecto, `Google Satelital`, `Esri Satelital`, `Esri Calles`), anillos de **800 m / 1.050 m**, **18 paraderos Red** compatibles, marcadores de **Guardia Vieja** y **Pepe Vila**, y **carrusel de fotos + Lightbox a pantalla completa** al hacer click en cada departamento.
3. **`reporte_diario.md`**: Resumen con avisos nuevos de score ≥ 75, bajas de precio, paradero Red más cercano, conteo de fotos y plantilla de primer mensaje.

> **Automatización sugerida:** Puedes programar el script `run_pipeline.py` dos veces al día (09:00 y 18:30) en el Programador de Tareas de Windows o usar el comando `/schedule` en el chat.

---

## 4. Plantilla de Primer Mensaje (Optimizada para Gato)

> *Hola, ¿cómo estás? Me interesa el departamento de 2 dormitorios con estacionamiento en [DIRECCIÓN].*
> *Tenemos renta líquida demostrable superior a 3x el arriendo, cotizaciones y carpeta lista para entrega inmediata.*
> *Quería confirmar 4 puntos antes de coordinar visita:*
> *1. ¿Sigue disponible y desde qué fecha?*
> *2. ¿Cuál fue el monto de los gastos comunes de los últimos 2–3 meses?*
> *3. Vivimos con 1 gato adulto de interior (muy tranquilo); instalaríamos malla protectora removible si no tiene. ¿El propietario y reglamento lo permiten?*
> *4. ¿El estacionamiento es subterráneo e individual?*
> *¡Muchas gracias!*
