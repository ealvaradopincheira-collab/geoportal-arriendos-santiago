"""Colector de alertas de portales vía IMAP o archivos .eml locales (con extracción de fotos)."""

from __future__ import annotations

from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
import imaplib
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from ..models import RawListing
from ..normalize import strip_accents

_PORTAL_DOMAINS = {
    "portalinmobiliario.com": "PortalInmobiliario",
    "mercadolibre.cl": "PortalInmobiliario",
    "toctoc.com": "Toctoc",
    "goplaceit.com": "GoPlaceIt",
    "yapo.cl": "Yapo",
}

_EXCLUDED_URL_PARTS = (
    "unsubscribe",
    "desuscribir",
    "baja",
    "ayuda",
    "privacidad",
    "terminos",
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "twitter.com",
    "youtube.com",
    "play.google.com",
    "apps.apple.com",
)

_EXCLUDED_IMG_PARTS = (
    "logo",
    "icon",
    "icono",
    "favicon",
    "pixel",
    "spacer",
    "tracking",
    "badge",
    "sprite",
    "facebook",
    "instagram",
    "linkedin",
    "twitter",
    "youtube",
    "whatsapp",
    "appstore",
    "google-play",
    "1x1",
)


def _detect_portal(sender: str, url: str) -> str:
    combined = f"{sender} {url}".lower()
    for dom, name in _PORTAL_DOMAINS.items():
        if dom in combined:
            return name
    host = urlparse(url).netloc.lower()
    return host or "AlertaEmail"


def _is_candidate_listing_url(url: str) -> bool:
    low = url.lower()
    if not low.startswith(("http://", "https://")):
        return False
    if any(part in low for part in _EXCLUDED_URL_PARTS):
        return False
    return any(dom in low for dom in _PORTAL_DOMAINS) or any(
        kw in low for kw in ("arriendo", "departamento", "depto", "propiedad", "mlc-", "inmueble")
    )


def _upgrade_photo_url(url: str) -> str:
    """Promueve miniaturas mlstatic (-I.jpg / -V.jpg) a mayor resolución (-O.jpg)."""
    if "mlstatic.com" in url.lower():
        return re.sub(r"-[IV]\.(jpg|jpeg|png|webp)(\?.*)?$", r"-O.\1\2", url, flags=re.IGNORECASE)
    return url


def _is_valid_photo_tag(img_tag: Any) -> str | None:
    src = str(img_tag.get("src") or img_tag.get("data-src") or "").strip()
    if not src or not src.lower().startswith(("http://", "https://")):
        return None
    low = src.lower()
    if any(part in low for part in _EXCLUDED_IMG_PARTS):
        return None
    alt = str(img_tag.get("alt") or "").lower()
    if any(part in alt for part in ("logo", "icono", "facebook", "instagram", "twitter")):
        return None
    for dim_attr in ("width", "height"):
        dim_val = str(img_tag.get(dim_attr) or "").strip()
        if dim_val.isdigit() and int(dim_val) <= 24:
            return None
    return _upgrade_photo_url(src)


def _extract_nearby_photos(anchor: Any) -> list[str]:
    """Busca imágenes asociadas al bloque contenedor de un enlace de aviso."""
    fotos: list[str] = []
    seen: set[str] = set()

    containers = [anchor]
    parent = anchor.parent
    for _ in range(3):
        if parent is not None:
            containers.append(parent)
            parent = parent.parent

    for container in containers:
        for img in container.find_all("img"):
            # Si subimos demasiado y hay múltiples enlaces de aviso distintos, detener búsqueda en ese nivel
            if container is not anchor and len(container.find_all("a", href=True)) > 4:
                continue
            photo_url = _is_valid_photo_tag(img)
            if photo_url and photo_url not in seen:
                seen.add(photo_url)
                fotos.append(photo_url)
        if fotos:
            break
    return fotos


def _extract_body(msg: EmailMessage) -> tuple[str, str]:
    html_parts: list[str] = []
    text_parts: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition") or "")
            if "attachment" in disp.lower():
                continue
            try:
                content = part.get_content()
            except Exception:
                payload = part.get_payload(decode=True) or b""
                content = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
            if ctype == "text/html":
                html_parts.append(str(content))
            elif ctype == "text/plain":
                text_parts.append(str(content))
    else:
        try:
            content = str(msg.get_content())
        except Exception:
            payload = msg.get_payload(decode=True) or b""
            content = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
        if msg.get_content_type() == "text/html":
            html_parts.append(content)
        else:
            text_parts.append(content)
    return "\n".join(html_parts), "\n".join(text_parts)


def parse_alert_email(msg: EmailMessage) -> list[RawListing]:
    """Extrae avisos individuales y sus fotos desde un correo de alerta de portales."""
    subject = str(msg.get("Subject") or "")
    sender = str(msg.get("From") or "")
    html_body, text_body = _extract_body(msg)

    results: list[RawListing] = []
    seen_urls: set[str] = set()

    if html_body:
        soup = BeautifulSoup(html_body, "html.parser")
        for anchor in soup.find_all("a", href=True):
            href = str(anchor["href"]).strip()
            if not _is_candidate_listing_url(href):
                continue
            clean_url = href.split("#")[0]
            if clean_url in seen_urls:
                continue
            seen_urls.add(clean_url)

            parent_text = " ".join((anchor.parent.get_text(" ", strip=True) if anchor.parent else "").split())
            link_text = " ".join(anchor.get_text(" ", strip=True).split())
            context = parent_text if len(parent_text) >= len(link_text) else link_text
            if not context:
                context = subject

            price_m = re.search(r"(\$\s*\d{3}(?:\.\d{3})+|\d+(?:[.,]\d+)?\s*UF)", context, re.IGNORECASE)
            comuna = ""
            clean_ctx = strip_accents(f"{context} {subject}")
            if "nunoa" in clean_ctx:
                comuna = "Ñuñoa"
            elif "santiago" in clean_ctx:
                comuna = "Santiago"

            fotos = _extract_nearby_photos(anchor)

            results.append(
                RawListing(
                    fuente=_detect_portal(sender, clean_url),
                    url=clean_url,
                    titulo=link_text or subject or "Aviso desde alerta",
                    descripcion=context,
                    comuna=comuna,
                    arriendo_raw=price_m.group(1) if price_m else None,
                    fotos=fotos,
                )
            )

    if not results and text_body:
        for url_m in re.finditer(r"https?://[^\s<>\"']+", text_body):
            url = url_m.group(0).rstrip(".,;)")
            if not _is_candidate_listing_url(url) or url in seen_urls:
                continue
            seen_urls.add(url)
            start = max(0, url_m.start() - 180)
            end = min(len(text_body), url_m.end() + 180)
            snippet = " ".join(text_body[start:end].split())
            price_m = re.search(r"(\$\s*\d{3}(?:\.\d{3})+|\d+(?:[.,]\d+)?\s*uf)", strip_accents(snippet))
            comuna = "Ñuñoa" if "nunoa" in strip_accents(snippet + subject) else ("Santiago" if "santiago" in strip_accents(snippet + subject) else "")
            results.append(
                RawListing(
                    fuente=_detect_portal(sender, url),
                    url=url,
                    titulo=subject or "Aviso desde alerta",
                    descripcion=snippet,
                    comuna=comuna,
                    arriendo_raw=price_m.group(1) if price_m else None,
                )
            )

    return results


def _collect_local_eml(emails_dir: Path) -> list[RawListing]:
    listings: list[RawListing] = []
    if not emails_dir.exists():
        return listings
    for eml_path in sorted(emails_dir.glob("*.eml")):
        try:
            raw_bytes = eml_path.read_bytes()
            msg = BytesParser(policy=policy.default).parsebytes(raw_bytes)
            listings.extend(parse_alert_email(msg))
        except Exception:
            continue
    return listings


def _collect_imap(config: dict[str, Any]) -> list[RawListing]:
    imap_cfg = config.get("imap", {})
    host = os.environ.get(imap_cfg.get("host_env", "IMAP_HOST"), imap_cfg.get("default_host", "imap.gmail.com"))
    user = os.environ.get(imap_cfg.get("user_env", "IMAP_USER"), "").strip()
    password = os.environ.get(imap_cfg.get("password_env", "IMAP_PASSWORD"), "").strip()
    folder = os.environ.get(imap_cfg.get("folder_env", "IMAP_FOLDER"), imap_cfg.get("default_folder", "INBOX"))
    max_emails = int(imap_cfg.get("max_emails", 100))

    if not user or not password:
        return []

    listings: list[RawListing] = []
    client: imaplib.IMAP4_SSL | None = None
    try:
        client = imaplib.IMAP4_SSL(host, timeout=10)
        client.login(user, password)
        client.select(folder, readonly=True)
        status, data = client.search(None, "ALL")
        if status != "OK" or not data or not data[0]:
            return []
        msg_ids = data[0].split()[-max_emails:]
        for mid in msg_ids:
            st, msg_data = client.fetch(mid, "(RFC822)")
            if st != "OK" or not msg_data:
                continue
            for part in msg_data:
                if isinstance(part, tuple) and len(part) >= 2:
                    msg = BytesParser(policy=policy.default).parsebytes(part[1])
                    listings.extend(parse_alert_email(msg))
    except Exception:
        return listings
    finally:
        if client is not None:
            try:
                client.logout()
            except Exception:
                pass
    return listings


def collect_imap_and_eml(
    emails_dir: str | Path,
    config: dict[str, Any],
    offline: bool = False,
    skip_imap: bool = False,
) -> list[RawListing]:
    """Recolecta alertas desde archivos .eml locales y, si hay credenciales, desde IMAP."""
    listings = _collect_local_eml(Path(emails_dir))
    if not offline and not skip_imap:
        listings.extend(_collect_imap(config))
    return listings
