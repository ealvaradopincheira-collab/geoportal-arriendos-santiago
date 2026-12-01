"""Colectores híbridos de avisos (Portales en vivo, IMAP/EML, Multifamily/Local, Inbox manual)."""

from .imap_alerts import collect_imap_and_eml
from .live_portals import collect_live_portals
from .manual_inbox import collect_manual_inbox
from .multifamily import collect_multifamily

__all__ = [
    "collect_imap_and_eml",
    "collect_live_portals",
    "collect_multifamily",
    "collect_manual_inbox",
]
