"""HTTPS-only reader with pinned direct access or the configured HTTP CONNECT proxy."""
import base64
import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from urllib.parse import quote, unquote, unquote_to_bytes, urljoin, urlsplit, urlunsplit
from urllib.request import getproxies, proxy_bypass

from .adapters import crous
from .source_access import access_for
from .sources import HOSTS

AGENT = "LogementRadar"
DNS_FAILURE = "Résolution DNS impossible pour "
CONNECT_TIMEOUT = 8
READ_TIMEOUT = 15
BODY_LIMIT = 2_500_000
ROBOTS_LIMIT = 512_000
_LOCKS = {host: threading.Lock() for host in HOSTS}
_ROBOT_LOCKS = {host: threading.Lock() for host in HOSTS}
_NEXT = {}
_CACHE = {}
_CONTEXT = ssl.create_default_context()
_PACING = ContextVar("radar_origin_pacing", default=None)


@contextmanager
def persist_pacing(store):
    token = _PACING.set(store)
    try:
        yield
    finally:
        _PACING.reset(token)


def _delay_origin(host, delay):
    _NEXT[host] = max(_NEXT.get(host, 0), time.monotonic() + delay)
    if store := _PACING.get():
        store.defer_origin(host, time.time() + delay)



class AccessError(Exception):
    def __init__(self, message, outcome="unverified", *, status=None, url=None):
        super().__init__(message)
        self.outcome = outcome
        self.status = status
        self.url = url


class _TransportTimeout(AccessError):
    """An idempotent GET may repeat its timed-out connection or response read once."""


class SourceRestricted(AccessError):
    """Publisher policy disallows fetching before a request is attempted."""


class ReadDeferred(AccessError):
    """The host delay is still active; no request was sent for this page."""
    def __init__(self, reason="Lecture différée pour respecter le délai entre deux requêtes."):
        super().__init__(reason, "blocked")
        self.request_started = False


def safe_url(url):
    if not isinstance(url, str) or len(url) > 2500 or re.search(r"[\x00-\x20\\\x7f]", url):
        raise AccessError("URL invalide.")
    try:
        p = urlsplit(url)
        if p.scheme != "https" or p.username is not None or p.password is not None or p.port not in (443, None) or p.hostname not in HOSTS:
            raise AccessError("Hôte, protocole ou port hors périmètre.")
        if re.search(r"[\x00-\x1f\\\x7f]", unquote(p.path + p.query)) or ".." in unquote(p.path).split("/"):
            raise AccessError("Chemin invalide.")
    except ValueError as exc:
        raise AccessError("Adresse invalide.") from exc
    return urlunsplit(("https", p.hostname, quote(p.path or "/", safe="/%:@!$&'()*+,;=-._~"), quote(p.query, safe="=&;%+:@/?,$!()'*-._~"), ""))


def network_url(url: str) -> str:
    """Apply the publisher's policy before a network operation, including redirected hops."""
    target = safe_url(url)
    source = HOSTS[urlsplit(target).hostname]
    policy = access_for(source.domain)
    if policy.mode == "manual" or (policy.mode == "nonprofit" and not crous.request_permitted(target)):
        raise SourceRestricted(f"{source.name} se consulte manuellement. {policy.reason} "
                          "Vous pouvez ajouter l’annonce dans Radar.", "blocked")
    return target


def _addresses(host):
    reason = f"{DNS_FAILURE}{host} ; aucune adresse réseau obtenue pour ce site."
    try:
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise AccessError(reason) from exc
    if not addresses:
        raise AccessError(reason)
    for _, _, _, _, sockaddr in addresses:
        ip = ipaddress.ip_address(sockaddr[0].split("%")[0])
        if not ip.is_global or ip.is_multicast or getattr(ip, "ipv4_mapped", None):
            raise AccessError("Résolution vers une adresse non publique refusée.")
    return addresses


class _PinnedHTTPS(http.client.HTTPSConnection):
    def connect(self):
        # Connect to the vetted address itself. TLS still checks the original hostname.
        errors = []
        end = time.monotonic() + self.timeout
        for family, kind, proto, _, addr in _addresses(self.host):
            with_socket = socket.socket(family, kind, proto)
            try:
                remaining = end - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Délai de connexion dépassé.")
                with_socket.settimeout(remaining)
                with_socket.connect(addr)
                self.sock = _CONTEXT.wrap_socket(with_socket, server_hostname=self.host)
                return
            except ssl.SSLError:
                with_socket.close()
                raise
            except OSError as exc:
                with_socket.close()
                errors.append(exc)
        raise errors[-1]


def _connection(host):
    """Direct connections pin public DNS. A configured proxy resolves the allowlisted host itself."""
    routes = getproxies()
    proxy = routes.get("https") or routes.get("all")
    if not proxy or proxy_bypass(host + ":443"):
        return _PinnedHTTPS(host, timeout=CONNECT_TIMEOUT, context=_CONTEXT)
    if "://" not in proxy:
        proxy = "http://" + proxy
    try:
        parsed = urlsplit(proxy)
        if (parsed.scheme != "http" or not parsed.hostname or parsed.path not in ("", "/")
                or parsed.query or parsed.fragment or re.search(r"[\x00-\x20\\\x7f]", proxy)):
            raise ValueError
        port = parsed.port if parsed.port is not None else 80
        if not port:
            raise ValueError
    except ValueError:
        raise AccessError("Configuration du proxy invalide. Un proxy HTTP prenant en charge CONNECT est requis.") from None
    headers = {"Host": host + ":443"}
    if parsed.username is not None:
        credentials = unquote_to_bytes(parsed.username) + b":" + unquote_to_bytes(parsed.password or "")
        headers["Proxy-Authorization"] = "Basic " + base64.b64encode(credentials).decode("ascii")
    conn = http.client.HTTPSConnection(parsed.hostname, port, timeout=CONNECT_TIMEOUT, context=_CONTEXT)
    conn.set_tunnel(host, 443, headers=headers)
    return conn


def _transport_error(exc):
    if isinstance(exc, ssl.SSLCertVerificationError):
        return AccessError("Le certificat TLS du site n’a pas pu être vérifié.")
    refused = re.match(r"Tunnel connection failed: ([0-9]{3})\b", str(exc))
    if refused:
        status = int(refused[1])
        outcome = "blocked" if status in (401, 403, 407, 429, 451) else "unverified"
        return AccessError(f"Le proxy n’a pas établi la connexion (HTTP {status}).", outcome)
    return AccessError(f"Accès réseau impossible ({type(exc).__name__}).")


def check_source_connection(host):
    """Check the same HTTPS route used by the collector without fetching a page."""
    target = urlsplit(network_url(f"https://{host}/")).hostname
    conn = _connection(target)
    try:
        conn.connect()
    except (OSError, http.client.HTTPException) as exc:
        raise _transport_error(exc) from None
    finally:
        conn.close()


@dataclass
class Reply:
    url: str
    status: int
    headers: object
    body: str


def _retry_after(value):
    if value:
        try:
            if value.isdigit():
                return float(value)
            return max(0, parsedate_to_datetime(value).timestamp() - time.time())
        except (ValueError, OverflowError, TypeError):
            pass
    return None


def _request(url, limit, delay=0.35):
    p = urlsplit(network_url(url))
    host = p.hostname
    with _LOCKS[host]:
        pause = _NEXT.get(host, 0) - time.monotonic()
        if store := _PACING.get():
            pause = max(pause, store.origin_deadline(host) - time.time())
        if pause > threading.TIMEOUT_MAX:
            raise ReadDeferred(f"Lecture différée sur {host}. Le délai demandé dépasse la durée programmable.")
        if pause > 0:
            time.sleep(pause)
        conn = _connection(host)
        phase = "connexion HTTPS"
        try:
            conn.connect()
            # Direct and proxied TLS sockets get a fresh I/O timeout after the handshake.
            conn.sock.settimeout(READ_TIMEOUT)
            try:
                conn.request("GET", p.path + ("?" + p.query if p.query else ""), headers={
                    "User-Agent": AGENT + "/1.0", "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.2",
                    "Accept-Encoding": "identity", "Connection": "close",
                })
            except TimeoutError:
                raise AccessError("Délai dépassé pendant l’envoi de la requête.") from None
            phase = "lecture des en-têtes HTTP"
            resp = conn.getresponse()
            raw = b""
            if resp.status == 200:
                if resp.headers.get("Content-Encoding", "identity").lower() != "identity":
                    raise AccessError("Encodage de transport non pris en charge.")
                phase = "lecture du contenu HTTP"
                raw = resp.read(limit + 1)
                if len(raw) > limit:
                    raise AccessError("Page trop volumineuse.")
            if resp.status in (403, 429, 503):
                retry = _retry_after(resp.headers.get("Retry-After"))
                if retry is not None:
                    delay = max(delay, retry)
                elif resp.status == 429:
                    delay = max(delay, 900)
            encoding = resp.headers.get_content_charset() or "utf-8"
            try:
                body = raw.decode(encoding, errors="replace")
            except LookupError:
                body = raw.decode("utf-8", errors="replace")
            return Reply(url, resp.status, resp.headers, body)
        except TimeoutError:
            raise _TransportTimeout(f"Délai dépassé pendant la {phase}.") from None
        except (OSError, http.client.HTTPException) as exc:
            raise _transport_error(exc) from None
        finally:
            _delay_origin(host, delay)
            conn.close()


class Rules:
    """Case-insensitive agent names, longest matching rule, Allow wins ties, * and $."""
    def __init__(self, content):
        groups = []
        agents, records = [], []
        for line in content.splitlines():
            field, separator, value = line.split("#", 1)[0].partition(":")
            if not separator:
                continue
            field, value = field.strip().lower(), value.strip()
            if field == "user-agent":
                if records:
                    groups.append((agents, records))
                    agents, records = [], []
                agents.append(value.lower())
            elif agents and field in ("allow", "disallow", "crawl-delay", "request-rate"):
                records.append((field, value))
        groups.append((agents, records))
        rank = lambda names: max((len(n) if n != "*" else 0 for n in names if n and (n == "*" or n in AGENT.lower())), default=-1)
        best = max(rank(names) for names, _ in groups)
        self.delay = 0.35
        self.rules = []
        for names, records in groups:
            if best < 0 or rank(names) != best:
                continue
            for field, value in records:
                if field == "crawl-delay" and re.fullmatch(r"\d+(?:\.\d+)?", value):
                    self.delay = max(self.delay, float(value))
                elif field == "request-rate" and re.fullmatch(r"[1-9]\d*/\d+", value):
                    count, seconds = map(int, value.split("/"))
                    self.delay = max(self.delay, seconds / count)
                elif field in ("allow", "disallow") and value:
                    # Direct matching below avoids pathological wildcard regular expressions.
                    pattern = value.rstrip("$").split("*")
                    self.rules.append((len(value.replace("*", "").rstrip("$")), field == "allow", pattern, value.endswith("$"), value))

    def blocking_rule(self, path):
        """Return the publisher's matching Disallow pattern, or None when this path is allowed."""
        matched = []
        for length, allow, parts, anchored_end, original in self.rules:
            if not path.startswith(parts[0]):
                continue
            if len(parts) == 1:
                if not anchored_end or path == parts[0]:
                    matched.append((length, allow, original))
                continue
            pos = len(parts[0])
            for part in parts[1:-1]:
                start = path.find(part, pos)
                if start < 0:
                    break
                pos = start + len(part)
            else:
                last = parts[-1]
                if (path[pos:].endswith(last) if anchored_end else last in path[pos:]):
                    matched.append((length, allow, original))
        _, allowed, rule = max(matched, key=lambda match: match[:2], default=(0, True, None))
        return None if allowed else rule

    def permits(self, path):
        return self.blocking_rule(path) is None


_REDIRECTS = (301, 302, 303, 307, 308)


def _retry_timeout(operation, *args):
    try:
        return operation(*args)
    except _TransportTimeout:
        pass
    try:
        return operation(*args)
    except _TransportTimeout as exc:
        raise AccessError(f"{exc} Échec après 2 tentatives.") from None
    except ReadDeferred as exc:
        exc.request_started = True
        raise


def _rules(host):
    with _ROBOT_LOCKS[host]:
        entry = _CACHE.get(host)
        if entry and time.monotonic() < entry[0]:
            result = entry[1]
        else:
            url = f"https://{host}/robots.txt"
            try:
                for _ in range(4):
                    r = _retry_timeout(_request, url, ROBOTS_LIMIT)
                    if r.status not in _REDIRECTS:
                        break
                    url = safe_url(urljoin(url, r.headers.get("Location", "")))
                    if urlsplit(url).hostname != host:
                        raise AccessError("Redirection de robots.txt vers un autre hôte, accès suspendu.", "blocked")
                if r.status in (404, 410):
                    result = Rules("")
                elif r.status != 200:
                    raise AccessError(f"robots.txt HTTP {r.status} ; parcours suspendu.", "blocked")
                elif r.body.lstrip().startswith("<"):
                    raise AccessError("robots.txt renvoie une page HTML ; parcours suspendu.", "blocked")
                else:
                    result = Rules(r.body)
                    # robots.txt was itself a request to this origin. Apply the
                    # newly advertised spacing before the first content request.
                    if result.delay > 0.35:
                        with _LOCKS[host]:
                            _delay_origin(host, result.delay)
            except ReadDeferred:
                # The host clock determines the next attempt; a cooldown is not a robots.txt error.
                raise
            except AccessError as exc:
                result = exc
            _CACHE[host] = (time.monotonic() + (90 if isinstance(result, AccessError) else 3600), result)
        if isinstance(result, AccessError):
            raise AccessError(str(result), result.outcome)
        return result


def _permitted_page(url, redirected):
    p = urlsplit(network_url(url))
    rules = _rules(p.hostname)
    path_query = p.path + ("?" + p.query if p.query else "")
    rule = rules.blocking_rule(path_query)
    decoded = unquote(path_query)
    if rule is None and decoded != path_query:
        rule = rules.blocking_rule(decoded)
    if rule is not None:
        # The destination may contain tracking values, access tokens or a saved search.
        destination = urlunsplit((p.scheme, p.netloc, p.path, "", ""))
        stage = "après redirection" if redirected else "à l’adresse initiale"
        raise AccessError(f"Accès refusé par robots.txt {stage} sur {destination} (Disallow: {rule}).",
                          "blocked", url=destination)
    return _request(url, BODY_LIMIT, rules.delay)


def read_page(url):
    url = network_url(url)
    visited = set()
    for _ in range(5):
        if url in visited:
            raise AccessError("Boucle de redirections.")
        visited.add(url)
        try:
            reply = _retry_timeout(_permitted_page, url, len(visited) > 1)
        except ReadDeferred as exc:
            exc.request_started = exc.request_started or len(visited) > 1
            raise
        if reply.status in _REDIRECTS:
            location = reply.headers.get("Location")
            if not location:
                raise AccessError("Redirection sans cible.")
            url = network_url(urljoin(url, location))
            continue
        if reply.status in (401, 403, 429, 451):
            raise AccessError(f"HTTP {reply.status} ; accès refusé ou limité.", "blocked")
        if reply.status in (404, 410):
            raise AccessError(f"HTTP {reply.status}.", "unavailable", status=reply.status, url=url)
        if reply.status != 200:
            raise AccessError(f"HTTP {reply.status}.")
        if not re.search(r"text/html|application/xhtml", reply.headers.get("Content-Type", ""), re.I):
            raise AccessError("La ressource n’est pas une page HTML.")
        return reply
    raise AccessError("Trop de redirections.")
