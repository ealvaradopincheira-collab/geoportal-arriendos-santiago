"""Persistencia SQLite, deduplicación multiportal, historial de precios y fotos."""

from __future__ import annotations

from datetime import date, datetime
import sqlite3
from pathlib import Path
from typing import Iterable

from .geo_metro import haversine_m
from .models import ProcessedListing


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS listings (
    id_unico TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    tipo_propiedad TEXT NOT NULL DEFAULT 'departamento',
    fuente TEXT NOT NULL,
    url TEXT NOT NULL,
    titulo TEXT NOT NULL,
    descripcion TEXT,
    comuna TEXT,
    direccion TEXT,
    lat REAL,
    lon REAL,
    arriendo_clp INTEGER NOT NULL,
    ggcc_clp INTEGER NOT NULL,
    ggcc_estimado INTEGER NOT NULL,
    costo_total_clp INTEGER NOT NULL,
    m2_utiles REAL,
    precio_por_m2 REAL,
    dormitorios INTEGER,
    banos INTEGER,
    estacionamiento INTEGER,
    estacionamiento_opcional INTEGER,
    falso_2d INTEGER,
    bodega INTEGER,
    conexion_lavadora INTEGER,
    orientacion TEXT,
    dueno_directo INTEGER,
    estado_gato TEXT,
    mallas_detectadas INTEGER,
    terraza_cerrada INTEGER,
    estacion_cercana TEXT,
    lineas_metro TEXT,
    tier_metro INTEGER,
    dist_caminable_m REAL,
    minutos_caminata REAL,
    minutos_providencia INTEGER,
    minutos_la_reina INTEGER,
    paradero_cercano TEXT,
    recorridos_bus TEXT,
    destinos_bus TEXT,
    dist_paradero_m REAL,
    score REAL,
    categoria_presupuesto TEXT,
    motivo_descarte TEXT,
    primera_deteccion TEXT NOT NULL,
    ultima_deteccion TEXT NOT NULL,
    precio_inicial_clp INTEGER NOT NULL,
    baja_precio_clp INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_listings_fp ON listings(fingerprint);

CREATE TABLE IF NOT EXISTS price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    id_unico TEXT NOT NULL,
    fecha TEXT NOT NULL,
    costo_total_clp INTEGER NOT NULL,
    arriendo_clp INTEGER NOT NULL,
    ggcc_clp INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    id_unico TEXT NOT NULL,
    fuente TEXT NOT NULL,
    url TEXT NOT NULL,
    costo_total_clp INTEGER NOT NULL,
    dueno_directo INTEGER NOT NULL DEFAULT 0,
    UNIQUE(id_unico, url)
);

CREATE TABLE IF NOT EXISTS listing_photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    id_unico TEXT NOT NULL,
    url_remota TEXT NOT NULL DEFAULT '',
    ruta_local TEXT NOT NULL DEFAULT '',
    orden INTEGER NOT NULL DEFAULT 0,
    origen TEXT NOT NULL DEFAULT '',
    UNIQUE(id_unico, url_remota, ruta_local)
);

CREATE TABLE IF NOT EXISTS geocache (
    query TEXT PRIMARY KEY,
    lat REAL NOT NULL,
    lon REAL NOT NULL
);
"""


def _ensure_migrations(conn: sqlite3.Connection) -> None:
    """Agrega columnas nuevas de paraderos en bases de datos creadas previamente."""
    existing_cols = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(listings)").fetchall()
    }
    migrations = {
        "tipo_propiedad": "TEXT NOT NULL DEFAULT 'departamento'",
        "paradero_cercano": "TEXT",
        "recorridos_bus": "TEXT",
        "destinos_bus": "TEXT",
        "dist_paradero_m": "REAL",
    }
    for col_name, col_type in migrations.items():
        if col_name not in existing_cols:
            conn.execute(f"ALTER TABLE listings ADD COLUMN {col_name} {col_type}")
    conn.commit()


def connect_db(db_path: str | Path) -> sqlite3.Connection:
    """Abre conexión SQLite e inicializa/migra esquema si es necesario."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    _ensure_migrations(conn)
    return conn


def _merge_unique_str_list(a: list[str], b: list[str]) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for val in [*a, *b]:
        s = str(val or "").strip()
        if s and s not in seen:
            seen.add(s)
            merged.append(s)
    return merged


def _should_replace_primary(
    existing_cost: int,
    existing_dueno: bool,
    candidate: ProcessedListing,
) -> bool:
    """Prioriza dueño directo o menor costo total al consolidar duplicados."""
    if candidate.dueno_directo and not existing_dueno:
        return True
    if candidate.dueno_directo == existing_dueno and candidate.costo_total_clp < existing_cost:
        return True
    return False


def _find_matching_row(conn: sqlite3.Connection, item: ProcessedListing) -> sqlite3.Row | None:
    """Busca coincidencia exacta por fingerprint o por proximidad geográfica (<120 m) + precio ±8%."""
    row = conn.execute(
        "SELECT * FROM listings WHERE fingerprint = ? LIMIT 1",
        (item.fingerprint,),
    ).fetchone()
    if row is not None:
        return row

    if item.lat is None or item.lon is None:
        return None

    candidates = conn.execute(
        "SELECT * FROM listings WHERE tipo_propiedad = ? AND comuna = ? AND dormitorios = ? AND lat IS NOT NULL AND lon IS NOT NULL",
        (item.tipo_propiedad, item.comuna, item.dormitorios),
    ).fetchall()
    for cand in candidates:
        dist = haversine_m(item.lat, item.lon, float(cand["lat"]), float(cand["lon"]))
        if dist <= 120.0:
            base_cost = max(1, int(cand["costo_total_clp"]))
            if abs(item.costo_total_clp - base_cost) / base_cost <= 0.08:
                return cand
    return None


def deduplicate_batch(items: Iterable[ProcessedListing]) -> list[ProcessedListing]:
    """Deduplica avisos dentro de una misma corrida y fusiona fuentes y fotos."""
    kept: list[ProcessedListing] = []
    by_fp: dict[str, ProcessedListing] = {}

    for item in items:
        existing = by_fp.get(item.fingerprint)
        if existing is None and item.lat is not None and item.lon is not None:
            for cand in kept:
                if (
                    cand.tipo_propiedad == item.tipo_propiedad
                    and cand.comuna == item.comuna
                    and cand.dormitorios == item.dormitorios
                    and cand.lat is not None
                    and cand.lon is not None
                ):
                    if haversine_m(item.lat, item.lon, cand.lat, cand.lon) <= 120.0:
                        base_cost = max(1, cand.costo_total_clp)
                        if abs(item.costo_total_clp - base_cost) / base_cost <= 0.08:
                            existing = cand
                            break

        if existing is None:
            item.fuentes_alternativas = [f"{item.fuente}: {item.url}"]
            item.fotos = _merge_unique_str_list(item.fotos, [])
            item.fotos_locales = _merge_unique_str_list(item.fotos_locales, [])
            by_fp[item.fingerprint] = item
            kept.append(item)
            continue

        alt_entry = f"{item.fuente}: {item.url}"
        if alt_entry not in existing.fuentes_alternativas:
            existing.fuentes_alternativas.append(alt_entry)

        merged_fotos = _merge_unique_str_list(existing.fotos, item.fotos)
        merged_locales = _merge_unique_str_list(existing.fotos_locales, item.fotos_locales)
        existing.fotos = merged_fotos
        existing.fotos_locales = merged_locales

        if _should_replace_primary(existing.costo_total_clp, existing.dueno_directo, item):
            alts = list(existing.fuentes_alternativas)
            idx = kept.index(existing)
            item.fuentes_alternativas = alts
            item.fotos = merged_fotos
            item.fotos_locales = merged_locales
            kept[idx] = item
            by_fp[item.fingerprint] = item

    return kept


def save_listing_photos(
    conn: sqlite3.Connection,
    id_unico: str,
    fotos_remotas: Iterable[str],
    fotos_locales: Iterable[str],
    origen: str = "",
) -> None:
    """Guarda o actualiza URLs remotas y rutas locales de fotos en listing_photos."""
    orden = 0
    for url_r in fotos_remotas:
        u = str(url_r or "").strip()
        if not u:
            continue
        conn.execute(
            "INSERT OR IGNORE INTO listing_photos (id_unico, url_remota, ruta_local, orden, origen) VALUES (?, ?, '', ?, ?)",
            (id_unico, u, orden, origen),
        )
        orden += 1
    for path_l in fotos_locales:
        p = str(path_l or "").strip()
        if not p:
            continue
        conn.execute(
            "INSERT OR IGNORE INTO listing_photos (id_unico, url_remota, ruta_local, orden, origen) VALUES (?, '', ?, ?, ?)",
            (id_unico, p, orden, origen or "local"),
        )
        orden += 1


def _load_photos_for_id(conn: sqlite3.Connection, id_unico: str) -> tuple[list[str], list[str]]:
    rows = conn.execute(
        "SELECT url_remota, ruta_local FROM listing_photos WHERE id_unico = ? ORDER BY orden ASC, id ASC",
        (id_unico,),
    ).fetchall()
    remotas: list[str] = []
    locales: list[str] = []
    seen_r: set[str] = set()
    seen_l: set[str] = set()
    for r in rows:
        u = str(r["url_remota"] or "").strip()
        p = str(r["ruta_local"] or "").strip()
        if u and u not in seen_r:
            seen_r.add(u)
            remotas.append(u)
        if p and p not in seen_l:
            seen_l.add(p)
            locales.append(p)
    return remotas, locales


def upsert_listings(
    conn: sqlite3.Connection,
    items: Iterable[ProcessedListing],
    today_str: str | None = None,
) -> list[ProcessedListing]:
    """Inserta o actualiza avisos deduplicados y calcula días publicado + baja de precio."""
    today_iso = today_str or date.today().isoformat()
    today_dt = datetime.fromisoformat(today_iso).date()
    deduped = deduplicate_batch(items)
    persisted: list[ProcessedListing] = []

    for item in deduped:
        existing = _find_matching_row(conn, item)
        if existing is None:
            item.primera_deteccion = today_iso
            item.ultima_deteccion = today_iso
            item.dias_publicado = 0
            item.precio_inicial_clp = item.costo_total_clp
            item.baja_precio_clp = 0
            item.es_nuevo = True
            target_id = item.id_unico

            conn.execute(
                """
                INSERT INTO listings (
                    id_unico, fingerprint, tipo_propiedad, fuente, url, titulo, descripcion, comuna, direccion,
                    lat, lon, arriendo_clp, ggcc_clp, ggcc_estimado, costo_total_clp,
                    m2_utiles, precio_por_m2, dormitorios, banos, estacionamiento,
                    estacionamiento_opcional, falso_2d, bodega, conexion_lavadora,
                    orientacion, dueno_directo, estado_gato, mallas_detectadas,
                    terraza_cerrada, estacion_cercana, lineas_metro, tier_metro,
                    dist_caminable_m, minutos_caminata, minutos_providencia, minutos_la_reina,
                    paradero_cercano, recorridos_bus, destinos_bus, dist_paradero_m,
                    score, categoria_presupuesto, motivo_descarte, primera_deteccion,
                    ultima_deteccion, precio_inicial_clp, baja_precio_clp
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    target_id, item.fingerprint, item.tipo_propiedad, item.fuente, item.url, item.titulo,
                    item.descripcion, item.comuna, item.direccion, item.lat, item.lon,
                    item.arriendo_clp, item.ggcc_clp, int(item.ggcc_estimado),
                    item.costo_total_clp, item.m2_utiles, item.precio_por_m2,
                    item.dormitorios, item.banos, item.estacionamiento,
                    int(item.estacionamiento_opcional), int(item.falso_2d), int(item.bodega),
                    int(item.conexion_lavadora), item.orientacion, int(item.dueno_directo),
                    item.estado_gato, int(item.mallas_detectadas), int(item.terraza_cerrada),
                    item.estacion_cercana, item.lineas_metro, item.tier_metro,
                    item.dist_caminable_m, item.minutos_caminata, item.minutos_providencia,
                    item.minutos_la_reina, item.paradero_cercano, item.recorridos_bus,
                    item.destinos_bus, item.dist_paradero_m, item.score,
                    item.categoria_presupuesto, item.motivo_descarte, item.primera_deteccion,
                    item.ultima_deteccion, item.precio_inicial_clp, item.baja_precio_clp,
                ),
            )
            conn.execute(
                "INSERT INTO price_history (id_unico, fecha, costo_total_clp, arriendo_clp, ggcc_clp) VALUES (?, ?, ?, ?, ?)",
                (target_id, today_iso, item.costo_total_clp, item.arriendo_clp, item.ggcc_clp),
            )
        else:
            target_id = str(existing["id_unico"])
            primera = str(existing["primera_deteccion"])
            primera_dt = datetime.fromisoformat(primera).date()
            precio_inicial = int(existing["precio_inicial_clp"])
            baja = max(0, precio_inicial - item.costo_total_clp)

            item.id_unico = target_id
            item.primera_deteccion = primera
            item.ultima_deteccion = today_iso
            item.dias_publicado = max(0, (today_dt - primera_dt).days)
            item.precio_inicial_clp = precio_inicial
            item.baja_precio_clp = baja
            item.es_nuevo = False

            replace_primary = _should_replace_primary(
                int(existing["costo_total_clp"]),
                bool(existing["dueno_directo"]),
                item,
            ) or item.url == existing["url"]

            if replace_primary:
                conn.execute(
                    """
                    UPDATE listings SET
                        fuente = ?, url = ?, titulo = ?, descripcion = ?, direccion = ?,
                        lat = COALESCE(?, lat), lon = COALESCE(?, lon),
                        arriendo_clp = ?, ggcc_clp = ?, ggcc_estimado = ?, costo_total_clp = ?,
                        m2_utiles = COALESCE(?, m2_utiles), precio_por_m2 = COALESCE(?, precio_por_m2),
                        estado_gato = ?, mallas_detectadas = ?, terraza_cerrada = ?,
                        estacion_cercana = ?, lineas_metro = ?, tier_metro = ?,
                        dist_caminable_m = ?, minutos_caminata = ?, minutos_providencia = ?,
                        minutos_la_reina = ?, paradero_cercano = ?, recorridos_bus = ?,
                        destinos_bus = ?, dist_paradero_m = ?, score = ?, categoria_presupuesto = ?,
                        motivo_descarte = ?, ultima_deteccion = ?, baja_precio_clp = ?
                    WHERE id_unico = ?
                    """,
                    (
                        item.fuente, item.url, item.titulo, item.descripcion, item.direccion,
                        item.lat, item.lon, item.arriendo_clp, item.ggcc_clp,
                        int(item.ggcc_estimado), item.costo_total_clp, item.m2_utiles,
                        item.precio_por_m2, item.estado_gato, int(item.mallas_detectadas),
                        int(item.terraza_cerrada), item.estacion_cercana, item.lineas_metro,
                        item.tier_metro, item.dist_caminable_m, item.minutos_caminata,
                        item.minutos_providencia, item.minutos_la_reina, item.paradero_cercano,
                        item.recorridos_bus, item.destinos_bus, item.dist_paradero_m,
                        item.score, item.categoria_presupuesto, item.motivo_descarte,
                        today_iso, baja, target_id,
                    ),
                )
            else:
                conn.execute(
                    "UPDATE listings SET ultima_deteccion = ?, score = ?, categoria_presupuesto = ?, motivo_descarte = ? WHERE id_unico = ?",
                    (today_iso, item.score, item.categoria_presupuesto, item.motivo_descarte, target_id),
                )

            last_price = conn.execute(
                "SELECT costo_total_clp FROM price_history WHERE id_unico = ? ORDER BY id DESC LIMIT 1",
                (target_id,),
            ).fetchone()
            if last_price is None or int(last_price["costo_total_clp"]) != item.costo_total_clp:
                conn.execute(
                    "INSERT INTO price_history (id_unico, fecha, costo_total_clp, arriendo_clp, ggcc_clp) VALUES (?, ?, ?, ?, ?)",
                    (target_id, today_iso, item.costo_total_clp, item.arriendo_clp, item.ggcc_clp),
                )

        save_listing_photos(
            conn,
            id_unico=target_id,
            fotos_remotas=item.fotos,
            fotos_locales=item.fotos_locales,
            origen=item.fuente,
        )
        remotas_db, locales_db = _load_photos_for_id(conn, target_id)
        item.fotos = remotas_db
        item.fotos_locales = locales_db

        all_urls = [(item.fuente, item.url, item.costo_total_clp, int(item.dueno_directo))]
        for alt in item.fuentes_alternativas:
            if ": " in alt:
                f_alt, u_alt = alt.split(": ", 1)
                all_urls.append((f_alt, u_alt, item.costo_total_clp, int(item.dueno_directo)))

        for f_src, u_src, c_src, d_src in all_urls:
            conn.execute(
                "INSERT OR IGNORE INTO sources (id_unico, fuente, url, costo_total_clp, dueno_directo) VALUES (?, ?, ?, ?, ?)",
                (target_id, f_src, u_src, c_src, d_src),
            )

        rows_src = conn.execute(
            "SELECT fuente, url FROM sources WHERE id_unico = ?",
            (target_id,),
        ).fetchall()
        item.fuentes_alternativas = [f"{r['fuente']}: {r['url']}" for r in rows_src]
        persisted.append(item)

    conn.commit()
    return persisted


def load_all_listings(conn: sqlite3.Connection) -> list[ProcessedListing]:
    """Carga todos los avisos persistidos en SQLite incluyendo sus fotos y fuentes."""
    rows = conn.execute("SELECT * FROM listings ORDER BY score DESC, costo_total_clp ASC").fetchall()
    result: list[ProcessedListing] = []
    for r in rows:
        primera_dt = datetime.fromisoformat(str(r["primera_deteccion"])).date()
        ultima_dt = datetime.fromisoformat(str(r["ultima_deteccion"])).date()
        srcs = conn.execute(
            "SELECT fuente, url FROM sources WHERE id_unico = ?",
            (r["id_unico"],),
        ).fetchall()
        remotas, locales = _load_photos_for_id(conn, str(r["id_unico"]))
        result.append(
            ProcessedListing(
                id_unico=str(r["id_unico"]),
                fingerprint=str(r["fingerprint"]),
                tipo_propiedad=str(r["tipo_propiedad"] or "departamento"),
                fuente=str(r["fuente"]),
                url=str(r["url"]),
                titulo=str(r["titulo"]),
                descripcion=str(r["descripcion"] or ""),
                comuna=str(r["comuna"] or ""),
                direccion=str(r["direccion"] or ""),
                lat=r["lat"],
                lon=r["lon"],
                arriendo_clp=int(r["arriendo_clp"]),
                ggcc_clp=int(r["ggcc_clp"]),
                ggcc_estimado=bool(r["ggcc_estimado"]),
                costo_total_clp=int(r["costo_total_clp"]),
                m2_utiles=r["m2_utiles"],
                precio_por_m2=r["precio_por_m2"],
                dormitorios=int(r["dormitorios"] or 0),
                banos=int(r["banos"] or 1),
                estacionamiento=int(r["estacionamiento"] or 0),
                estacionamiento_opcional=bool(r["estacionamiento_opcional"]),
                falso_2d=bool(r["falso_2d"]),
                bodega=bool(r["bodega"]),
                conexion_lavadora=bool(r["conexion_lavadora"]),
                orientacion=str(r["orientacion"] or ""),
                dueno_directo=bool(r["dueno_directo"]),
                estado_gato=str(r["estado_gato"] or "Por confirmar"),
                mallas_detectadas=bool(r["mallas_detectadas"]),
                terraza_cerrada=bool(r["terraza_cerrada"]),
                estacion_cercana=str(r["estacion_cercana"] or ""),
                lineas_metro=str(r["lineas_metro"] or ""),
                tier_metro=r["tier_metro"],
                dist_caminable_m=r["dist_caminable_m"],
                minutos_caminata=r["minutos_caminata"],
                minutos_providencia=r["minutos_providencia"],
                minutos_la_reina=r["minutos_la_reina"],
                paradero_cercano=str(r["paradero_cercano"] or ""),
                recorridos_bus=str(r["recorridos_bus"] or ""),
                destinos_bus=str(r["destinos_bus"] or ""),
                dist_paradero_m=r["dist_paradero_m"],
                score=float(r["score"] or 0.0),
                categoria_presupuesto=str(r["categoria_presupuesto"] or "Excedido"),
                motivo_descarte=r["motivo_descarte"],
                primera_deteccion=str(r["primera_deteccion"]),
                ultima_deteccion=str(r["ultima_deteccion"]),
                dias_publicado=max(0, (ultima_dt - primera_dt).days),
                precio_inicial_clp=int(r["precio_inicial_clp"]),
                baja_precio_clp=int(r["baja_precio_clp"] or 0),
                es_nuevo=(r["primera_deteccion"] == r["ultima_deteccion"]),
                fuentes_alternativas=[f"{s['fuente']}: {s['url']}" for s in srcs],
                fotos=remotas,
                fotos_locales=locales,
            )
        )
    return result
