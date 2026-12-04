"""Listing identity for comparisons. Always request the original published URL."""
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING = {"fbclid", "gclid", "msclkid", "xtor", "at_campaign", "at_medium"}


def normalize_url(value):
    """Enlève le suivi sans effacer les identifiants fonctionnels d'une annonce."""
    if not isinstance(value, str):
        return ""
    try:
        parts = urlsplit(value.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
            return ""
        host = parts.hostname.lower().removeprefix("www.")
        port = parts.port
        if ":" in host:
            host = f"[{host}]"
        if port and port != {"http": 80, "https": 443}[parts.scheme]:
            host += ":" + str(port)
        query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                       if not k.lower().startswith("utm_") and k.lower() not in TRACKING)
        # Certaines applications identifient chaque annonce par une route dans le fragment.
        fragment = parts.fragment if parts.fragment.startswith(("/", "!/")) else ""
        return urlunsplit(("https", host, parts.path.rstrip("/") or "/", urlencode(query), fragment))
    except ValueError:
        return ""
