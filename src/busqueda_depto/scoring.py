"""Motor de scoring ponderado (0-100) y filtros duros para perfil gato + Metro + Red."""

from __future__ import annotations

from typing import Any

from .models import ProcessedListing
from .normalize import get_profile_config


def score_listing(
    listing: ProcessedListing,
    config: dict[str, Any],
) -> tuple[float, str, str | None]:
    """Calcula (score_0_100, categoria_presupuesto, motivo_descarte) según perfil de propiedad."""
    prof_cfg = get_profile_config(config, listing.tipo_propiedad)
    objetivo = int(prof_cfg.get("presupuesto_total_objetivo", 700000))
    techo = int(prof_cfg.get("presupuesto_total_techo_negociable", 740000))
    dorm_min = int(prof_cfg.get("dormitorios_min", 2))
    estac_min = int(prof_cfg.get("estacionamiento_min", 1))
    radio_ideal = float(prof_cfg.get("radio_metro_ideal_m", 800))
    radio_max = float(prof_cfg.get("radio_metro_max_m", 1050))
    radio_descarte = float(prof_cfg.get("radio_metro_descarte_m", 1400))
    radio_paradero = float(prof_cfg.get("radio_paradero_bonus_m", 350))

    if listing.costo_total_clp <= objetivo:
        categoria = "Dentro"
    elif listing.costo_total_clp <= techo:
        categoria = "Negociable"
    else:
        categoria = "Excedido"

    motivos: list[str] = []
    if listing.estado_gato == "Descartado":
        motivos.append("Prohíbe mascotas")
    if listing.falso_2d or listing.dormitorios < dorm_min:
        motivos.append("Menos de 2 dormitorios reales" if not listing.falso_2d else "Falso 2D (1D + home office)")
    if listing.estacionamiento < estac_min:
        motivos.append("Sin estacionamiento")
    if listing.costo_total_clp <= 0:
        motivos.append("Precio no informado")
    elif listing.costo_total_clp > techo:
        motivos.append(f"Supera techo negociable (${techo:,})".replace(",", "."))
    if listing.dist_caminable_m is not None and listing.dist_caminable_m > radio_descarte:
        motivos.append(f"Muy lejos del Metro ({int(round(listing.dist_caminable_m))} m > {int(radio_descarte)} m)")

    if motivos:
        listing.score = 0.0
        listing.categoria_presupuesto = categoria
        listing.motivo_descarte = "; ".join(motivos)
        return 0.0, categoria, listing.motivo_descarte

    pesos = config.get("pesos_scoring", {})
    w_pres = float(pesos.get("presupuesto", 35))
    w_metro = float(pesos.get("metro", 30))
    w_gato = float(pesos.get("gato", 15))
    w_hab = float(pesos.get("habitabilidad", 10))
    w_com = float(pesos.get("comercial", 10))

    # 1. Presupuesto proporcional al objetivo del perfil (35%)
    c = listing.costo_total_clp
    umbral_bajo = int(round(objetivo * 0.88))
    umbral_medio = int(round(objetivo * 0.94))
    if c <= umbral_bajo:
        f_pres = 1.0
    elif c <= umbral_medio:
        f_pres = 0.92
    elif c <= objetivo:
        f_pres = 0.88 - 0.16 * ((c - umbral_medio) / max(1, objetivo - umbral_medio))
    else:
        f_pres = 0.55 - 0.25 * ((c - objetivo) / max(1, techo - objetivo))
    if listing.ggcc_estimado:
        f_pres = max(0.0, f_pres - 0.06)

    # 2. Conectividad Metro + Locomoción Red (30%)
    if listing.tier_metro == 1:
        f_tier = 1.0
    elif listing.tier_metro == 2:
        f_tier = 0.78
    elif listing.tier_metro == 3:
        f_tier = 0.55
    else:
        f_tier = 0.40

    if listing.dist_caminable_m is None:
        f_dist = 0.50
    elif listing.dist_caminable_m <= radio_ideal:
        f_dist = 1.0
    elif listing.dist_caminable_m <= radio_max:
        f_dist = 0.82 - 0.22 * ((listing.dist_caminable_m - radio_ideal) / max(1.0, radio_max - radio_ideal))
    else:
        f_dist = 0.45 - 0.25 * ((listing.dist_caminable_m - radio_max) / max(1.0, radio_descarte - radio_max))

    f_metro = 0.55 * f_tier + 0.45 * max(0.0, f_dist)

    if listing.dist_paradero_m is not None and listing.dist_paradero_m <= radio_paradero:
        destinos_low = (listing.destinos_bus or "").lower()
        has_prov = "providencia" in destinos_low or "guardia vieja" in destinos_low
        has_lr = "reina" in destinos_low or "pepe vila" in destinos_low
        if has_prov and has_lr:
            f_metro = min(1.0, f_metro + 0.08)
        elif has_prov or has_lr:
            f_metro = min(1.0, f_metro + 0.04)

    # 3. Perfil Gato y Seguridad (15%)
    if listing.estado_gato == "Apto":
        f_gato = 0.80
    else:
        f_gato = 0.45
    if listing.mallas_detectadas:
        f_gato += 0.20
    elif listing.terraza_cerrada:
        f_gato += 0.10
    f_gato = min(1.0, f_gato)

    # 4. Habitabilidad (10%)
    f_hab = 0.0
    if listing.m2_utiles is not None:
        if listing.m2_utiles >= 55:
            f_hab += 0.35
        elif listing.m2_utiles >= 48:
            f_hab += 0.22
        else:
            f_hab += 0.10
    else:
        f_hab += 0.15
    if listing.banos >= 2:
        f_hab += 0.25
    else:
        f_hab += 0.10
    if listing.conexion_lavadora:
        f_hab += 0.15
    if listing.bodega:
        f_hab += 0.15
    if listing.orientacion in {"Norte", "Oriente", "Nororiente"}:
        f_hab += 0.10
    f_hab = min(1.0, f_hab)

    # 5. Ventaja comercial (10%)
    f_com = 0.25
    if listing.dueno_directo:
        f_com += 0.45
    if not listing.ggcc_estimado:
        f_com += 0.15
    if listing.dias_publicado >= 21 or listing.baja_precio_clp > 0:
        f_com += 0.15
    if listing.estacionamiento_opcional:
        f_com = max(0.0, f_com - 0.15)
    f_com = min(1.0, f_com)

    total_score = round(
        w_pres * f_pres + w_metro * f_metro + w_gato * f_gato + w_hab * f_hab + w_com * f_com,
        1,
    )
    listing.score = total_score
    listing.categoria_presupuesto = categoria
    listing.motivo_descarte = None
    return total_score, categoria, None
