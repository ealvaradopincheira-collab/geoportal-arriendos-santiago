"""Cliente con caché diario para obtener el valor de la UF en CLP."""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from typing import Any

import requests


def get_uf_value(
    cache_path: str | Path,
    fallback_clp: float = 38500.0,
    offline: bool = False,
    timeout: float = 5.0,
) -> float:
    """Retorna el valor UF del día desde caché local, mindicador.cl o fallback."""
    cache_file = Path(cache_path)
    today_str = date.today().isoformat()

    if cache_file.exists():
        try:
            payload: dict[str, Any] = json.loads(cache_file.read_text(encoding="utf-8"))
            if payload.get("fecha") == today_str and isinstance(payload.get("valor"), (int, float)):
                return float(payload["valor"])
        except (OSError, ValueError, TypeError):
            pass

    if not offline:
        try:
            resp = requests.get("https://mindicador.cl/api/uf", timeout=timeout)
            resp.raise_for_status()
            data = resp.json()
            serie = data.get("serie") or []
            if serie and isinstance(serie[0].get("valor"), (int, float)):
                valor = float(serie[0]["valor"])
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(
                    json.dumps({"fecha": today_str, "valor": valor}, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                return valor
        except (requests.RequestException, ValueError, KeyError, IndexError):
            pass

    # Si existe una caché previa aunque no sea de hoy, preferirla frente al fallback estático
    if cache_file.exists():
        try:
            payload = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(payload.get("valor"), (int, float)):
                return float(payload["valor"])
        except (OSError, ValueError, TypeError):
            pass

    return float(fallback_clp)
