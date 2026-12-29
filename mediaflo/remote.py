"""Remote access: one MediaFlo shows and controls another over Tailscale, or on the local network.

The MediaFlo shared listens on its Tailscale address, answers only computers on the tailnet, and asks each request for
its pairing code. Tailscale encrypts the connection, so the requests are plain HTTP with JSON:

    GET  /api/v1/state    what automation, the file list, and plugins are doing (see RemoteControl.remote_state)
    POST /api/v1/action   {"action": name, ...} to run automation, match, apply, and so on

Requests carry the code as `Authorization: Bearer <code>`.

Since MediaFlo 1.19.0, GET /api/v1/state takes ?search=<words>, ?filter=review|matched|unmatched, and ?limit=<n> for
part of the file list (the first 500 otherwise); its answer gives "itemTotal", every file, and "itemMatches", those
matching, and "theme", "light" or "dark"; 1.19.1 adds "palette", {"background", "foreground", "accent"} as #rrggbb,
the colors this MediaFlo's others are mixed from. A file's details carry "summaries"."diff", what applying does in one line.
Older MediaFlo ignores the query and leaves the new keys out, so devices filter what they get themselves.

With local network access on too, it listens on every address and also answers private ones (192.168.x.x, 10.x.x.x,
172.16–31.x.x, fd00::/8). Nothing encrypts those, so they must use HTTPS, with this computer's own certificate (see
certificate()). The pairing link carries the certificate's SHA-256 fingerprint, so the other device trusts only it; a
device given the address by hand asks GET /api/v1/hello?nonce=… first, and trusts the certificate it saw only when the
proof that comes back, an HMAC of the nonce and that fingerprint keyed with the pairing code, shows this computer knows
the code. Only then does it send the code. One port serves both: a connection that starts a TLS handshake is answered
over TLS, any other as plain HTTP, which only the tailnet and this computer may use.

Since MediaFlo 1.19.7, "pluginImages": true in the state says plugins may describe posters and details pages. A panel
has "layout" ("list" or "posters") and "details" (the page of the item last opened, or null); its items have "image"
(an opaque token), "badge", "percent" (-1 for none) and "opens". Two more actions:

    {"action": "plugin_image", "plugin": id, "image": token, "size": "small"|"large"}
        -> {"ok": true, "image": "data:image/jpeg;base64,…"}, 360 px or 1280 px
    {"action": "plugin_details", "plugin": id, "item": item id}
        -> {"ok", "message", "details": the page or null}

and plugin_action also takes a key from the page's "actions", with the page's id (or a row's) as items.

Since MediaFlo 1.20.2, GET /api/v1/state answers with `ETag: "<hex>"`, 32 hex digits of the SHA-256 of the exact JSON
body. A request that carries `If-None-Match: "<hex>"` with the ETag of a body it already has is answered `304 Not
Modified` with no body (`Content-Length: 0`, the same ETag) when the state, asked for the same way, has not changed;
otherwise it gets the 200 and body as before. The ETag belongs to one query: ?search, ?filter, and ?limit each give
their own state, and so their own ETag. Only /api/v1/state does this, after the pairing code has been checked. A
list of ETags, `W/` prefixes, and `*` in If-None-Match are understood. MediaFlo that does not know it ignores
If-None-Match and sends no ETag, and a device that does not know it ignores the ETag, so both keep working. The
shared MediaFlo keeps the state it built for each query for STATE_KEPT seconds, which every device asking in that time
shares, and forgets it as soon as it is asked to do anything.

The window that shows the other MediaFlo is RemoteWindow,
in remote_view.py; what the shared one answers with is in ui_remote.py.
"""

import hashlib
import hmac
import ipaddress
import json
import logging
import math
import os
import re
import secrets
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import shiboken6
from PySide6.QtCore import QByteArray, QCryptographicHash, QDir, QObject, QSysInfo, QTimer, QUrl, Signal
from PySide6.QtNetwork import (QHostAddress, QNetworkAccessManager, QNetworkInterface, QNetworkReply, QNetworkRequest,
                               QSsl, QSslCertificate, QSslConfiguration, QSslError, QSslKey, QSslSocket, QTcpServer)

from .i18n import tr

logger = logging.getLogger(__name__)

API = 1
DEFAULT_PORT = 47823
ENABLED = "remote/enabled"
PORT = "remote/port"
CODE = "remote/code"
PLUGINS = "remote/plugins"
LAN = "remote/lan"
# Whether computers on the tailnet may connect; on unless turned off, as it was before MediaFlo 1.19.8 asked.
TAILSCALE = "remote/tailscale"
CERTIFICATE = "remote/certificate"
CERTIFICATE_KEY = "remote/certificate_key"
SESSIONS = "remote/sessions"
# Tailscale gives each computer an address in these ranges.
TAILNET = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
# Addresses on a home or office network.
LOCAL = (ipaddress.ip_network("10.0.0.0/8"), ipaddress.ip_network("172.16.0.0/12"), ipaddress.ip_network("192.168.0.0/16"),
         ipaddress.ip_network("fd00::/8"))
# Names a local network gives, as opposed to Tailscale's.
LOCAL_SUFFIXES = (".local", ".lan", ".home", ".home.arpa", ".internal")
# Letters and digits that cannot be mistaken for one another when read off one screen and typed on another.
CODE_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
MAX_REQUEST = 256 * 1024
REQUEST_TIMEOUT = 15_000
# After this many wrong codes from one computer, it has to wait before trying again.
MAX_FAILURES = 10
FAILURE_WINDOW = 600


@dataclass(frozen=True)
class Options:
    enabled: bool = False
    port: int = DEFAULT_PORT
    code: str = ""
    plugins: bool = True
    lan: bool = False
    tailscale: bool = True

    @property
    def sharing(self):
        """Whether this MediaFlo is shared at all: turned on, over Tailscale, the local network, or both."""
        return self.enabled and (self.tailscale or self.lan)


def new_code():
    """A pairing code like K7QM-2HXP-9RTD-4WVA: 80 random bits, in groups that are easy to read out."""
    letters = "".join(secrets.choice(CODE_LETTERS) for _ in range(16))
    return "-".join(letters[start:start + 4] for start in range(0, 16, 4))


def clean_code(code):
    """A code as typed, without spaces or dashes and in capitals, so K7qm 2hxp… matches K7QM-2HXP-…."""
    return "".join(char for char in str(code or "").upper() if char.isalnum())


# The pairing codes and the certificate's key are kept in the keyring, as the metadata keys are (see keystore.py).
CODE_ACCOUNT = "remote-pairing-code"
CERTIFICATE_KEY_ACCOUNT = "remote-certificate-key"
SESSION_CODES_ACCOUNT = "remote-computers"
SESSION_CODES = "remote/session_codes"


def load_code(settings):
    from . import keystore
    return keystore.load_private(settings, CODE_ACCOUNT, CODE)


def options(settings):
    port = settings.value(PORT, DEFAULT_PORT, type=int)
    return Options(enabled=settings.value(ENABLED, False, type=bool), port=port if 1024 <= port <= 65535 else DEFAULT_PORT,
                   code=load_code(settings), plugins=settings.value(PLUGINS, True, type=bool),
                   lan=settings.value(LAN, False, type=bool), tailscale=settings.value(TAILSCALE, True, type=bool))


def ensure_code(settings):
    """This computer's pairing code, made the first time it is needed."""
    from . import keystore
    code = load_code(settings)
    if not clean_code(code):
        code = new_code()
        keystore.save_private(settings, CODE_ACCOUNT, CODE, code)
    return code


def save_options(settings, enabled, port, code, plugins=True, lan=None, tailscale=None):
    settings.setValue(ENABLED, bool(enabled))
    if lan is not None:
        settings.setValue(LAN, bool(lan))
    if tailscale is not None:
        settings.setValue(TAILSCALE, bool(tailscale))
    settings.setValue(PLUGINS, bool(plugins))
    settings.setValue(PORT, int(port))
    from . import keystore
    keystore.save_private(settings, CODE_ACCOUNT, CODE, code)


PAIRING = "mediaflo://pair"


def pairing_link(name, host, port, code, lan="", fingerprint=""):
    """What MediaFlo Remote on a phone or tablet scans or pastes to add this computer:
    mediaflo://pair?name=media-server&host=100.101.12.34&port=47823&code=K7QM-2HXP-9RTD-4WVA, and with local network
    access on, &lan=192.168.1.20&fp=<the certificate's SHA-256 fingerprint>. `host` may be "" with only a local address."""
    from urllib.parse import urlencode

    values = {"name": name, "host": host, "port": int(port), "code": code}
    if lan and fingerprint:
        values.update(lan=lan, fp=fingerprint)
    return f"{PAIRING}?{urlencode(values)}"


def certificate(settings):
    """(certificate PEM, private key PEM) this computer serves HTTPS on the local network with, made the first time:
    a self-signed P-256 certificate. Devices trust it by its fingerprint, so it needs no authority or host name."""
    from . import keystore
    pem, key = settings.value(CERTIFICATE, "", type=str), keystore.load_private(settings, CERTIFICATE_KEY_ACCOUNT, CERTIFICATE_KEY)
    if pem and key and not QSslCertificate(QByteArray(pem.encode("ascii"))).isNull():
        return pem, key
    import datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    private = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"MediaFlo on {computer_name()}"[:64])])
    now = datetime.datetime.now(datetime.timezone.utc)
    made = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(private.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=365 * 30))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(private, hashes.SHA256()))
    pem = made.public_bytes(serialization.Encoding.PEM).decode("ascii")
    key = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode("ascii")
    settings.setValue(CERTIFICATE, pem)
    keystore.save_private(settings, CERTIFICATE_KEY_ACCOUNT, CERTIFICATE_KEY, key)
    return pem, key


def fingerprint(certificate_pem):
    """A certificate's SHA-256 fingerprint as lowercase hex, as the pairing link carries it."""
    found = QSslCertificate(QByteArray(certificate_pem.encode("ascii")) if isinstance(certificate_pem, str) else certificate_pem)
    return bytes(found.digest(QCryptographicHash.Algorithm.Sha256).toHex().data()).decode("ascii") if not found.isNull() else ""


def hello_proof(code, nonce, print_):
    """What answers GET /api/v1/hello: proof that whoever holds the certificate `print_` also knows the pairing code."""
    return hmac.new(clean_code(code).encode("ascii"), f"mediaflo-hello:{nonce}:{print_}".encode("ascii"), "sha256").hexdigest()


def qr_matrix(text):
    """`text` as a QR code's rows of dark (True) and light modules, without the quiet zone around it; None when the
    qrcode package is not installed."""
    try:
        import qrcode
        from qrcode.constants import ERROR_CORRECT_M
    except ImportError:
        return None
    code = qrcode.QRCode(border=0, error_correction=ERROR_CORRECT_M)
    code.add_data(text)
    code.make(fit=True)
    return code.get_matrix()


def qr_pixmap(text, size, ratio=1.0):
    """`text` as a QR code `size` logical pixels square, dark on white with the quiet zone scanners need, whatever the
    theme; None without the qrcode package."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QPainter, QPixmap

    matrix = qr_matrix(text)
    if not matrix:
        return None
    modules = len(matrix) + 8
    pixels = max(modules, round(size * ratio))
    pixmap = QPixmap(pixels, pixels)
    pixmap.fill(QColor("white"))
    painter = QPainter(pixmap)
    step = pixels / modules
    for row, line in enumerate(matrix):
        for column, dark in enumerate(line):
            if dark:
                painter.fillRect(QRectF((column + 4) * step, (row + 4) * step, step + 0.5, step + 0.5), QColor("black"))
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def computer_name():
    return QSysInfo.machineHostName() or tr("This computer")


def tailnet_address(text):
    """Whether `text`, an IP address, is a Tailscale one."""
    try:
        address = ipaddress.ip_address(str(text).split("%")[0])
    except ValueError:
        return False
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return any(address in network for network in TAILNET if network.version == address.version)


def _address(text):
    try:
        address = ipaddress.ip_address(str(text).split("%")[0])
    except ValueError:
        return None
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address


def local_address(text):
    """Whether `text`, an IP address, is one on a home or office network, not Tailscale's."""
    address = _address(text)
    return address is not None and any(address in network for network in LOCAL if network.version == address.version) \
        and not tailnet_address(str(address))


def allowed_peer(text, lan=False, tailscale=True):
    """Whether a computer at `text` may connect: this one, with `tailscale` one on the tailnet, and with `lan` one on
    the local network."""
    address = _address(text)
    if address is None:
        return False
    return address.is_loopback or (tailscale and tailnet_address(str(address))) or (lan and local_address(str(address)))


def needs_tls(text):
    """Whether a computer at `text` must use HTTPS: any but the tailnet and this computer."""
    address = _address(text)
    return address is None or not (address.is_loopback or tailnet_address(str(address)))


def secure_host(host):
    """Whether MediaFlo Remote reaches `host` over HTTPS: a local network address or name. Tailscale addresses and
    names use plain HTTP, which Tailscale encrypts, and which MediaFlo before 1.18.1 only answers."""
    host = str(host).strip().strip("[]").lower().rstrip(".")
    if _address(host) is not None:
        return local_address(host)
    return host.endswith(LOCAL_SUFFIXES)


def tailscale_addresses():
    """This computer's Tailscale IPv4 addresses; none when Tailscale is not connected."""
    found = []
    for address in QNetworkInterface.allAddresses():
        text = address.toString()
        if "." in text and ":" not in text and tailnet_address(text):
            found.append(text)
    return found


def lan_addresses():
    """This computer's local network IPv4 addresses, home networks' 192.168.x.x first; none off a network."""
    found = []
    for address in QNetworkInterface.allAddresses():
        text = address.toString()
        if "." in text and ":" not in text and local_address(text):
            found.append(text)
    return sorted(found, key=lambda text: (not text.startswith("192.168."), text))


def lan_networks():
    """This computer's local networks, such as 192.168.1.0/24, home networks first; none off a network."""
    found = []
    for interface in QNetworkInterface.allInterfaces():
        for entry in interface.addressEntries():
            text = entry.ip().toString()
            if "." in text and ":" not in text and local_address(text) and entry.prefixLength() > 0:
                network = str(ipaddress.ip_network(f"{text}/{entry.prefixLength()}", strict=False))
                if network not in found:
                    found.append(network)
    return sorted(found, key=lambda text: (not text.startswith("192.168."), text))


def linux_firewall_command(port, networks):
    """What lets the local network reach `port` through ufw, the firewall many Linux desktops turn on, which drops
    connections from other devices without saying so."""
    network = networks[0] if networks else "192.168.1.0/24"
    return f"sudo ufw allow from {network} to any port {int(port)} proto tcp"


FIREWALL_RULE = "MediaFlo Remote access"


def firewall_command(port, lan=False, tailscale=True):
    """The command that lets computers on the tailnet (with `tailscale`) and the local network's (with `lan`) reach
    `port` through Windows Firewall, replacing the rule an earlier port made."""
    rule = f'name="{FIREWALL_RULE}"'
    remote = ",".join([*(["100.64.0.0/10"] if tailscale or not lan else []), *(["LocalSubnet"] if lan else [])])
    return (f"/c netsh advfirewall firewall delete rule {rule} >nul & netsh advfirewall firewall add rule {rule} "
            f"dir=in action=allow protocol=TCP localport={int(port)} remoteip={remote}")


def allow_through_firewall(port, lan=False, tailscale=True):
    """Ask Windows, with its administrator prompt, to let other computers on the tailnet, and with `lan` on the local
    network, reach `port`. Whether the prompt opened; the rule is only made if the user agrees there."""
    if sys.platform != "win32":
        return False
    import ctypes
    return ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", firewall_command(port, lan, tailscale), None, 0) > 32


def _session_key(session):
    return f"{session.get('address', '')}:{session.get('port', DEFAULT_PORT)}"


def load_sessions(settings):
    """The other MediaFlos this one connects to, as [{"name", "address", "port", "code"}], with "fingerprint" for one
    reached on the local network once its certificate is trusted. Their pairing codes are kept in the keyring, by
    address and port; a code still in the list from before is moved there when the list is next saved."""
    from . import keystore
    try:
        sessions = json.loads(settings.value(SESSIONS, "[]", type=str) or "[]")
    except ValueError:
        return []
    try:
        codes = json.loads(keystore.load_private(settings, SESSION_CODES_ACCOUNT, SESSION_CODES) or "{}")
    except ValueError:
        codes = {}
    codes = codes if isinstance(codes, dict) else {}
    kept = []
    for session in sessions if isinstance(sessions, list) else []:
        if isinstance(session, dict) and str(session.get("address", "")).strip():
            port = session.get("port", DEFAULT_PORT)
            entry = {"name": str(session.get("name", "")).strip() or str(session["address"]).strip(),
                     "address": str(session["address"]).strip(),
                     "port": port if isinstance(port, int) and 1 <= port <= 65535 else DEFAULT_PORT}
            entry["code"] = str(codes.get(_session_key(session)) or codes.get(_session_key(entry)) or session.get("code", ""))
            kept.append(entry)
            print_ = session.get("fingerprint")
            if isinstance(print_, str) and re.fullmatch(r"[0-9a-f]{64}", print_):
                kept[-1]["fingerprint"] = print_
            # When it last answered, as seconds since 1970, for the tip on its button.
            if isinstance(session.get("lastSeen"), (int, float)) and session["lastSeen"] > 0:
                kept[-1]["lastSeen"] = float(session["lastSeen"])
    return kept


def save_sessions(settings, sessions):
    """Keep the other MediaFlos, their pairing codes in the keyring when there is one."""
    from . import keystore
    sessions = [session for session in sessions if isinstance(session, dict)]
    codes = {_session_key(session): session.get("code", "") for session in sessions if session.get("code")}
    keystore.save_private(settings, SESSION_CODES_ACCOUNT, SESSION_CODES, json.dumps(codes) if codes else "")
    settings.setValue(SESSIONS, json.dumps([{key: value for key, value in session.items() if key != "code"} for session in sessions]))


# Plugins describe what other computers may see and do with transcoder.setRemote(); see docs/plugins.md.
LEVELS = ("good", "warning", "bad", "info", "remote", "muted")
SETTING_TYPES = ("switch", "choice", "number", "text", "folder")
PICKS = ("", "files", "folder")
KEY = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
MAX_PANEL_ITEMS = 500
LAYOUTS = ("list", "posters")
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png")
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_LISTING = 2000


def _text(value, limit=200):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def _choice_value(value):
    """Choices travel as text, whatever the plugin gave, so both ends compare them the same way."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value) if isinstance(value, (str, int, float)) else None


def image_file(path, folder):
    """The file `path` names when it is a JPEG or PNG of at most 20 MB inside `folder`, a plugin's own data folder,
    or None."""
    if not isinstance(path, str) or not path or len(path) > 2000 or folder is None:
        return None
    try:
        found, root = Path(path).resolve(), Path(folder).resolve()
        if found.suffix.lower() not in IMAGE_SUFFIXES or not found.is_file() or not found.is_relative_to(root):
            return None
        return found if found.stat().st_size <= MAX_IMAGE_BYTES else None
    except (OSError, ValueError, RuntimeError):
        return None


def image_token(path):
    """An opaque name for the image file `path`, which changes when the file does, or "" when it cannot be read."""
    import hashlib
    try:
        info = Path(path).stat()
    except OSError:
        return ""
    return "i" + hashlib.sha256(f"{path}|{info.st_size}|{info.st_mtime_ns}".encode("utf-8", "replace")).hexdigest()[:16]


def _image(images, path):
    """The token `images` gives the image at `path`, "" when there is none or it is refused."""
    if images is None or not isinstance(path, str) or not path:
        return ""
    token = images(path)
    return token if isinstance(token, str) else ""


def _clean_actions(raw_actions, limit, plain=False):
    actions, keys = [], set()
    for raw in list(raw_actions or [])[:limit]:
        if not isinstance(raw, dict):
            continue
        key = raw.get("key")
        if not isinstance(key, str) or not KEY.match(key) or key in keys or not _text(raw.get("label"), 60):
            continue
        keys.add(key)
        action = {"key": key, "label": _text(raw.get("label"), 60), "icon": _text(raw.get("icon"), 40),
                  "note": _text(raw.get("note"), 300), "enabled": raw.get("enabled", True) is not False,
                  "primary": raw.get("primary") is True, "danger": raw.get("danger") is True,
                  "confirm": _text(raw.get("confirm"), 300)}
        if not plain:
            extensions = [extension.lower().lstrip(".") for extension in list(raw.get("extensions") or [])[:40]
                          if isinstance(extension, str) and re.fullmatch(r"\.?[A-Za-z0-9]{1,10}", extension)]
            action.update(pick=raw.get("pick") if raw.get("pick") in PICKS else "", extensions=extensions,
                          items=raw.get("items") is True)
        actions.append(action)
    return actions


def _level(value):
    return value if value in LEVELS else "muted"


def clean_details(raw, images=None):
    """The page of one item a plugin described, as clean_panel keeps it, or None when there is none."""
    if not isinstance(raw, dict):
        return None
    identifier = raw.get("id")
    identifier = str(identifier)[:2000] if isinstance(identifier, (str, int)) and not isinstance(identifier, bool) else ""
    if not identifier:
        return None
    badges = [{"label": _text(badge.get("label"), 40), "level": _level(badge.get("level"))}
              for badge in list(raw.get("badges") or [])[:8] if isinstance(badge, dict) and _text(badge.get("label"), 40)]
    sections = []
    for section in list(raw.get("sections") or [])[:12]:
        if not isinstance(section, dict):
            continue
        facts = [{"label": _text(fact.get("label"), 120), "value": _text(fact.get("value"), 300),
                  "badge": _text(fact.get("badge"), 40), "level": _level(fact.get("level"))}
                 for fact in list(section.get("facts") or [])[:16] if isinstance(fact, dict)]
        rows, seen = [], set()
        for row in list(section.get("rows") or [])[:200]:
            if not isinstance(row, dict):
                continue
            row_id = row.get("id")
            row_id = str(row_id)[:2000] if isinstance(row_id, (str, int)) and not isinstance(row_id, bool) else ""
            if not row_id or row_id in seen:
                continue
            seen.add(row_id)
            rows.append({"id": row_id, "title": _text(row.get("title"), 300) or row_id, "detail": _text(row.get("detail"), 300),
                         "status": _text(row.get("status"), 80), "level": _level(row.get("level"))})
        sections.append({"heading": _text(section.get("heading"), 120), "facts": facts, "rows": rows})
    text = raw.get("text")
    return {"id": identifier, "title": _text(raw.get("title"), 300) or identifier, "subtitle": _text(raw.get("subtitle"), 300),
            "image": _image(images, raw.get("image")), "backdrop": _image(images, raw.get("backdrop")),
            "text": text.replace("\r\n", "\n").strip()[:4000] if isinstance(text, str) else "",
            "badges": badges, "sections": sections, "actions": _clean_actions(raw.get("actions"), 8, plain=True)}


def clean_panel(description, images=None):
    """A plugin's remote description, keeping only what is well formed: {summary, layout, items, settings, actions,
    details}. None when it is not a description at all. `images`, when given, is called with an image path and returns
    the token that stands for it, or "" when the path is refused; without it no images are kept."""
    if not isinstance(description, dict):
        return None
    items, seen = [], set()
    for raw in list(description.get("items") or [])[:MAX_PANEL_ITEMS]:
        if not isinstance(raw, dict):
            continue
        identifier = raw.get("id")
        identifier = str(identifier)[:2000] if isinstance(identifier, (str, int)) and not isinstance(identifier, bool) else ""
        if not identifier or identifier in seen:
            continue
        seen.add(identifier)
        progress = _number(raw.get("progress"))
        items.append({"id": identifier, "title": _text(raw.get("title"), 300) or identifier,
                      "detail": _text(raw.get("detail"), 300), "status": _text(raw.get("status"), 80),
                      "level": raw.get("level") if raw.get("level") in LEVELS else "muted",
                      "progress": progress if progress is not None and 0 <= progress <= 1 else -1,
                      "image": _image(images, raw.get("image")), "badge": _text(raw.get("badge"), 24),
                      "percent": int(percent) if (percent := _number(raw.get("percent"))) is not None and 0 <= percent <= 100 else -1,
                      "opens": raw.get("opens") is True})
    settings, keys = [], set()
    for raw in list(description.get("settings") or [])[:40]:
        if not isinstance(raw, dict) or raw.get("type") not in SETTING_TYPES:
            continue
        key = raw.get("key")
        if not isinstance(key, str) or not KEY.match(key) or key in keys:
            continue
        kind = raw["type"]
        setting = {"key": key, "type": kind, "label": _text(raw.get("label"), 120) or key, "note": _text(raw.get("note"), 300),
                   "enabled": raw.get("enabled", True) is not False}
        if kind == "switch":
            setting["value"] = raw.get("value") is True
        elif kind == "choice":
            options = []
            for option in list(raw.get("options") or [])[:100]:
                option = option if isinstance(option, dict) else {"value": option, "label": option}
                value = _choice_value(option.get("value"))
                if value is not None:
                    options.append({"value": value, "label": _text(option.get("label"), 120) or _text(value, 120)})
            if not options:
                continue
            value = _choice_value(raw.get("value"))
            setting.update(options=options, value=value if value is not None else "")
        elif kind == "number":
            minimum, maximum = _number(raw.get("minimum")), _number(raw.get("maximum"))
            minimum = int(minimum) if minimum is not None else 0
            maximum = int(maximum) if maximum is not None else 999_999
            if minimum > maximum:
                continue
            value = _number(raw.get("value"))
            setting.update(minimum=minimum, maximum=maximum, suffix=_text(raw.get("suffix"), 20),
                           value=min(maximum, max(minimum, int(value))) if value is not None else minimum)
        elif kind == "folder":
            # A folder somewhere the plugin can see, such as on its server. With `browse`, other computers can ask the
            # plugin to list a folder there, and see what it found in `listing`.
            setting.update(value=raw.get("value")[:500] if isinstance(raw.get("value"), str) else "",
                           placeholder=_text(raw.get("placeholder"), 120), browse=raw.get("browse") is True,
                           listing=clean_listing(raw.get("listing")))
        else:
            setting.update(value=raw.get("value")[:500] if isinstance(raw.get("value"), str) else "",
                           placeholder=_text(raw.get("placeholder"), 120))
        keys.add(key)
        settings.append(setting)
    actions = _clean_actions(description.get("actions"), 12)
    return {"summary": _text(description.get("summary"), 300),
            "layout": description.get("layout") if description.get("layout") in LAYOUTS else "list",
            "items": items, "settings": settings, "actions": actions, "details": clean_details(description.get("details"), images)}


def _path(value):
    return value[:2000] if isinstance(value, str) else ""


def clean_listing(listing):
    """A plugin's listing of a folder for a browsable folder setting: {"path", "parent", "folders": [{"name", "path"}],
    "more", "loading", "problem"}, or None when it sent none."""
    if not isinstance(listing, dict):
        return None
    folders = []
    for entry in list(listing.get("folders") or [])[:MAX_LISTING]:
        if isinstance(entry, dict) and _path(entry.get("path")):
            folders.append({"name": _text(entry.get("name"), 300) or _path(entry.get("path")), "path": _path(entry.get("path"))})
    return {"path": _path(listing.get("path")), "parent": _path(listing.get("parent")), "folders": folders,
            "more": listing.get("more") is True or len(list(listing.get("folders") or [])) > MAX_LISTING,
            "loading": listing.get("loading") is True, "problem": _text(listing.get("problem"), 300)}


def setting_value(setting, value):
    """`value` as `setting` takes it, or None when it cannot take it."""
    kind = setting["type"]
    if kind == "switch":
        return value if isinstance(value, bool) else None
    if kind == "choice":
        value = _choice_value(value)
        return value if any(option["value"] == value for option in setting["options"]) else None
    if kind == "number":
        value = _number(value)
        if value is None or not float(value).is_integer() or not setting["minimum"] <= value <= setting["maximum"]:
            return None
        return int(value)
    return value if isinstance(value, str) and len(value) <= 500 else None


def places(folders=()):
    """Where browsing this computer starts: the home folder, the given folders, such as Automation's watched ones,
    and the drives on Windows. [{"name", "path"}]."""
    found, seen = [], set()

    def add(name, path):
        key = os.path.normcase(os.path.abspath(path))
        if key not in seen and os.path.isdir(path):
            seen.add(key)
            found.append({"name": name, "path": os.path.abspath(path)})

    add(tr("Home"), str(Path.home()))
    for folder in folders:
        add(Path(folder).name or str(folder), str(folder))
    for drive in QDir.drives():
        add(drive.absolutePath(), drive.absolutePath())
    return found


def browse(path, extensions=()):
    """The folders and files in `path`, for choosing them from another computer: {"path", "parent", "folders",
    "files", "more"}, each entry {"name", "path"} (files also "size"). Hidden ones are left out, and files only
    with one of `extensions` when given. Raises OSError when the folder cannot be read."""
    folder = Path(path).expanduser()
    if not folder.is_absolute():
        raise OSError(tr("Choose a folder by its full path."))
    folder = Path(os.path.abspath(folder))
    if not folder.is_dir():
        raise OSError(tr("{v0} is not a folder on this computer.").format(v0=str(folder)))
    wanted = {extension.lower().lstrip(".") for extension in extensions}
    folders, files, more = [], [], False
    with os.scandir(folder) as entries:
        for entry in sorted(entries, key=lambda entry: entry.name.lower()):
            if entry.name.startswith(".") or entry.name.startswith("$"):
                continue
            if len(folders) + len(files) >= MAX_LISTING:
                more = True
                break
            try:
                if entry.is_dir():
                    folders.append({"name": entry.name, "path": entry.path})
                elif entry.is_file() and (not wanted or Path(entry.name).suffix.lower().lstrip(".") in wanted):
                    files.append({"name": entry.name, "path": entry.path, "size": entry.stat().st_size})
            except OSError:
                continue
    parent = folder.parent
    return {"path": str(folder), "parent": "" if parent == folder else str(parent), "folders": folders, "files": files,
            "more": more}


# How long the state built for one query is reused (see Server.state_body); shorter than the devices' polls.
STATE_KEPT = 1.0


def matches_etag(header, tag):
    """Whether an If-None-Match header names `tag`: one ETag or a list, `W/` marks ignored, `*` for any."""
    for given in header.split(","):
        given = given.strip()
        if given == "*" or given.removeprefix("W/") == tag:
            return True
    return False


REASONS = {200: "OK", 304: "Not Modified", 400: "Bad Request", 401: "Unauthorized", 404: "Not Found", 405: "Method Not Allowed",
           409: "Conflict", 413: "Payload Too Large", 429: "Too Many Requests", 500: "Internal Server Error"}


class _TlsListener(QTcpServer):
    """A listener whose connections are QSslSockets, so each can start TLS once its first byte says it wants it."""

    def incomingConnection(self, handle):  # noqa: N802  Qt's name.
        socket = QSslSocket(self)
        if socket.setSocketDescriptor(handle):
            self.addPendingConnection(socket)
        else:
            socket.deleteLater()


class Server(QObject):
    """Answers other MediaFlos. `handler` gives remote_state() and remote_action(request), which run on the main
    thread like everything else the window does, so they can use its state directly."""

    def __init__(self, handler, parent=None):
        super().__init__(parent)
        self.handler = handler
        self.code = ""
        self.lan = False
        self.tailscale = True
        self.certificate = None
        self.key = None
        self.print = ""
        self.server = _TlsListener(self)
        self.server.newConnection.connect(self._connected)
        self.buffers = {}
        # Every connection still open, and those that have sent their first byte, so are known to be plain HTTP or TLS.
        self.sockets = set()
        self.decided = set()
        self.failures = {}
        # The state built for each query: {query: (when, JSON body, ETag)}; see state_body().
        self.states = {}

    def use_certificate(self, pem, key):
        """Serve HTTPS with this certificate and key (PEM)."""
        self.certificate = QSslCertificate(QByteArray(pem.encode("ascii")))
        self.key = QSslKey(QByteArray(key.encode("ascii")), QSsl.KeyAlgorithm.Ec)
        self.print = fingerprint(pem)

    @property
    def listening(self):
        return self.server.isListening()

    def address(self):
        return self.server.serverAddress().toString() if self.listening else ""

    def port(self):
        return self.server.serverPort() if self.listening else 0

    def listen(self, address, port):
        """Listen on `address`, such as this computer's Tailscale address, or "" for every address. False, with error()
        saying why, if it cannot."""
        self.close()
        host = QHostAddress(QHostAddress.SpecialAddress.Any) if not address else QHostAddress(address)
        return self.server.listen(host, port)

    def error(self):
        return self.server.errorString()

    def close(self):
        """Stop listening, and drop the connections still open, quietly."""
        if self.server.isListening():
            self.server.close()
        for socket in list(self.sockets):
            if shiboken6.isValid(socket):
                socket.disconnected.disconnect()
                socket.readyRead.disconnect()
                socket.abort()
                socket.deleteLater()
        self.sockets.clear()
        self.buffers.clear()
        self.decided.clear()

    def _connected(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            if not allowed_peer(socket.peerAddress().toString(), self.lan, self.tailscale):
                logger.info("Remote access refused a connection from %s, which is not on the tailnet", socket.peerAddress().toString())
                socket.abort()
                socket.deleteLater()
                continue
            self.buffers[socket] = b""
            self.sockets.add(socket)
            socket.readyRead.connect(lambda socket=socket: self._read(socket))
            socket.disconnected.connect(lambda socket=socket: self._gone(socket))
            if isinstance(socket, QSslSocket):
                socket.sslErrors.connect(lambda _errors, socket=socket: socket.abort())
            QTimer.singleShot(REQUEST_TIMEOUT, socket, socket.abort)

    def _decide(self, socket):
        """On a connection's first byte: start TLS for a handshake, keep plain HTTP from the tailnet or this computer,
        and drop plain HTTP from anywhere else. False while it is still undecided or was dropped."""
        if socket in self.decided:
            return True
        first = bytes(socket.peek(1).data())
        if not first:
            return False
        self.decided.add(socket)
        if first == b"\x16" and isinstance(socket, QSslSocket) and self.certificate is not None:
            configuration = QSslConfiguration.defaultConfiguration()
            configuration.setLocalCertificate(self.certificate)
            configuration.setPrivateKey(self.key)
            configuration.setPeerVerifyMode(QSslSocket.PeerVerifyMode.VerifyNone)
            configuration.setProtocol(QSsl.SslProtocol.TlsV1_2OrLater)
            socket.setSslConfiguration(configuration)
            socket.startServerEncryption()
            return False
        if needs_tls(socket.peerAddress().toString()):
            logger.info("Remote access refused plain HTTP from %s, which is not on the tailnet", socket.peerAddress().toString())
            socket.abort()
            return False
        return True

    def _gone(self, socket):
        self.buffers.pop(socket, None)
        self.decided.discard(socket)
        self.sockets.discard(socket)
        # A socket closed as the listener goes is already being deleted with it.
        if shiboken6.isValid(socket):
            socket.deleteLater()

    def _read(self, socket):
        if socket not in self.buffers or not self._decide(socket):
            return
        data = self.buffers[socket] + bytes(socket.readAll().data())
        self.buffers[socket] = data
        if len(data) > MAX_REQUEST:
            self._respond(socket, 413, {"error": "Request too large"})
            return
        head, found, body = data.partition(b"\r\n\r\n")
        if not found:
            return
        try:
            lines = head.decode("iso-8859-1").split("\r\n")
            method, target, _version = lines[0].split(" ", 2)
            headers = {name.strip().lower(): value.strip() for name, _, value in (line.partition(":") for line in lines[1:])}
            length = int(headers.get("content-length", "0") or 0)
        except ValueError:
            self._respond(socket, 400, {"error": "Bad request"})
            return
        if length < 0 or length > MAX_REQUEST:
            self._respond(socket, 413, {"error": "Request too large"})
            return
        if len(body) < length:
            return
        del self.buffers[socket]
        secure = isinstance(socket, QSslSocket) and socket.isEncrypted()
        status, answer, extra = self.answer(method, target, headers, body[:length], socket.peerAddress().toString(), secure)
        self._respond(socket, status, answer, extra)

    def handle(self, method, target, headers, body, peer, secure=False):
        """(status, JSON answer) for one request. `secure` says it came over this computer's TLS."""
        status, answer, _headers = self.answer(method, target, headers, body, peer, secure)
        if isinstance(answer, bytes):
            answer = json.loads(answer.decode("utf-8")) if answer else {}
        return status, answer

    def answer(self, method, target, headers, body, peer, secure=False):
        """(status, answer, extra headers) for one request. The answer is a dict, or JSON already written as bytes (the
        state), or empty bytes for a 304."""
        peer = peer.split("%")[0]
        path, _, query = target.partition("?")
        if path == "/api/v1/hello":
            return (*self.hello(method, query, secure), {})
        now = time.monotonic()
        recent = [moment for moment in self.failures.get(peer, []) if now - moment < FAILURE_WINDOW]
        self.failures[peer] = recent
        if len(recent) >= MAX_FAILURES:
            return 429, {"error": "Too many wrong pairing codes. Wait a few minutes and try again."}, {}
        scheme, _, given = headers.get("authorization", "").partition(" ")
        expected = clean_code(self.code)
        if not expected or scheme.lower() != "bearer" or not hmac.compare_digest(clean_code(given).encode(), expected.encode()):
            recent.append(now)
            return 401, {"error": "The pairing code does not match."}, {}
        self.failures.pop(peer, None)
        seen = getattr(self.handler, "remote_client_seen", None)
        if callable(seen):
            seen()
        try:
            if path == "/api/v1/state":
                if method != "GET":
                    return 405, {"error": "Use GET"}, {}
                # ?search=, ?filter=review|matched|unmatched, and ?limit= ask for part of the file list.
                from urllib.parse import parse_qs
                asked = {key: values[0] for key, values in parse_qs(query).items() if key in ("search", "filter", "limit") and values}
                body, tag = self.state_body(asked)
                if matches_etag(headers.get("if-none-match", ""), tag):
                    return 304, b"", {"ETag": tag}
                return 200, body, {"ETag": tag}
            if path == "/api/v1/action":
                if method != "POST":
                    return 405, {"error": "Use POST"}, {}
                try:
                    request = json.loads(body.decode("utf-8") or "{}")
                except (UnicodeDecodeError, ValueError):
                    return 400, {"error": "The request is not JSON"}, {}
                if not isinstance(request, dict) or not isinstance(request.get("action"), str):
                    return 400, {"error": "The request names no action"}, {}
                # What the action changes must show in the next state asked for, so none built before it is reused.
                self.states.clear()
                try:
                    answer = self.handler.remote_action(request)
                finally:
                    self.states.clear()
                return (200 if answer.get("ok") else 409), answer, {}
        except Exception:
            logger.exception("Remote access could not answer %s %s", method, path)
            return 500, {"error": "MediaFlo could not answer. See its log for details."}, {}
        return 404, {"error": "Not found"}, {}

    def state_body(self, asked):
        """(the state's JSON, its ETag) for a query. The state is built from the file list, automation, jobs, and plugin
        windows, which change in too many places to flag each one, so what was built less than STATE_KEPT seconds ago
        is reused, by every device asking, and the ETag is the hash of the JSON, so a device told nothing changed has
        what it has. Anything that changes the state through the server (an action) forgets it at once, and `forget()`
        does for a caller that knows better."""
        key = tuple(sorted(asked.items()))
        now = time.monotonic()
        kept = self.states.get(key)
        if kept is not None and now - kept[0] < STATE_KEPT:
            return kept[1], kept[2]
        state = self.handler.remote_state(asked) if asked else self.handler.remote_state()
        body = json.dumps(state).encode("utf-8")
        tag = '"' + hashlib.sha256(body).hexdigest()[:32] + '"'
        if len(self.states) >= 16:
            self.states.clear()
        self.states[key] = (now, body, tag)
        return body, tag

    def forget(self):
        """Build the state again the next time it is asked for."""
        self.states.clear()

    def hello(self, method, query, secure):
        """Proof for a device given this address by hand that the certificate it was shown is this computer's, which
        knows the pairing code. Only over TLS: plain HTTP has no certificate to vouch for."""
        from urllib.parse import parse_qs

        if method != "GET":
            return 405, {"error": "Use GET"}
        nonce = (parse_qs(query).get("nonce") or [""])[0]
        if not secure or not self.print or not re.fullmatch(r"[0-9a-f]{32,128}", nonce) or not clean_code(self.code):
            return 400, {"error": "Ask over HTTPS with a nonce"}
        return 200, {"api": API, "fingerprint": self.print, "proof": hello_proof(self.code, nonce, self.print)}

    def _respond(self, socket, status, answer, headers=None):
        self.buffers.pop(socket, None)
        body = answer if isinstance(answer, bytes) else json.dumps(answer).encode("utf-8")
        extra = "".join(f"{name}: {value}\r\n" for name, value in (headers or {}).items())
        kind = "" if status == 304 else "Content-Type: application/json; charset=utf-8\r\n"
        head = (f"HTTP/1.1 {status} {REASONS.get(status, 'Error')}\r\n{kind}{extra}"
                f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n")
        socket.write(head.encode("ascii") + body)
        socket.flush()
        socket.disconnectFromHost()


class Client(QObject):
    """Talks to one other MediaFlo. Each answer comes back as a signal: `stateReceived` with what it is doing,
    `actionFinished` with whether an action was done and what it said, and `failed` with why it could not be reached."""

    stateReceived = Signal(dict)
    # The other MediaFlo said the state is what it last sent (304): nothing to draw again.
    stateUnchanged = Signal()
    actionFinished = Signal(bool, str)
    # An action whose whole answer is wanted, such as file_details: its name, whether it was done, the message, and the answer.
    answered = Signal(str, bool, str, dict)
    browsed = Signal(bool, str, dict)
    failed = Signal(str)
    # A local network computer's certificate fingerprint, once it has shown it knows the pairing code.
    pinned = Signal(str)

    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = dict(session)
        self.network = QNetworkAccessManager(self)
        self.network.sslErrors.connect(self._ssl_errors)
        self.fetching = None
        self.again = False
        self.pending = set()
        # A local network address is reached over HTTPS, trusting only the certificate it has been shown to have.
        self.secure = secure_host(self.session["address"])
        # The part of the file list asked for: {"search", "filter", "limit"} (MediaFlo 1.19.0 answers to it).
        self.view = {}
        self.waiting = []
        self.greeting = None
        self.seen = ""
        self.nonce = ""
        # The ETag of the state last received and the query it was for; sent back as If-None-Match for the same query.
        self.etag = ("", "")

    def url(self, path):
        host = self.session["address"]
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return QUrl(f"{'https' if self.secure else 'http'}://{host}:{self.session['port']}{path}")

    def request(self, path):
        request = QNetworkRequest(self.url(path))
        request.setRawHeader(b"Authorization", f"Bearer {clean_code(self.session['code'])}".encode("ascii"))
        request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
        request.setTransferTimeout(10_000)
        return request

    def _go(self, start):
        """Send a request now, or once the certificate is trusted: the pairing code is never sent before."""
        if not self.secure or self.session.get("fingerprint"):
            start()
            return
        self.waiting.append(start)
        if self.greeting is None:
            self.nonce = secrets.token_hex(16)
            request = QNetworkRequest(self.url(f"/api/v1/hello?nonce={self.nonce}"))
            request.setTransferTimeout(10_000)
            self.greeting = self.network.get(request)
            self.pending.add(self.greeting)
            self.greeting.finished.connect(lambda reply=self.greeting: self._greeted(reply))

    @staticmethod
    def _print(reply):
        return bytes(reply.sslConfiguration().peerCertificate().digest(QCryptographicHash.Algorithm.Sha256).toHex().data()).decode("ascii")

    def _ssl_errors(self, reply, _errors):
        """Accept this computer's own certificate: the one it was paired with, or for the first hello, any, until the
        proof says whether to trust it."""
        print_ = self._print(reply)
        if reply is self.greeting:
            self.seen = print_
            reply.ignoreSslErrors()
        elif print_ and hmac.compare_digest(print_, self.session.get("fingerprint", "")):
            reply.ignoreSslErrors()

    def _greeted(self, reply):
        self.greeting = None
        status, answer, problem = self._answer(reply)
        waiting, self.waiting = self.waiting, []
        proof = str((answer or {}).get("proof", ""))
        if not problem and status == 200 and self.seen and \
                hmac.compare_digest(proof, hello_proof(self.session["code"], self.nonce, self.seen)):
            self.session["fingerprint"] = self.seen
            self.pinned.emit(self.seen)
            for start in waiting:
                start()
            return
        if self.fetching is True:
            self.fetching = None
        if not problem and status == 404:
            problem = tr("{v0} runs a different version of MediaFlo. Update MediaFlo on both computers.").format(v0=self.session["name"])
        self.failed.emit(problem or tr("{v0} could not show that it is the computer with this pairing code. Check the address and "
                                       "the code, and that local network access is on in its Settings → Remote access.").format(v0=self.session["name"]))

    def fetch_state(self):
        """Ask what the other MediaFlo is doing; one request at a time, so a slow answer is not asked for twice. Asked
        while one is on its way, as right after an action, it asks again once that answer is in, so what the action
        changed is not missed."""
        if self.fetching is not None:
            self.again = True
            return
        self.again = False
        self.fetching = True
        self._go(self._fetch)

    def _fetch(self):
        from urllib.parse import urlencode
        asked = {key: value for key, value in self.view.items() if value}
        query = urlencode(asked)
        request = self.request("/api/v1/state" + ("?" + query if query else ""))
        if self.etag[0] and self.etag[1] == query:
            request.setRawHeader(b"If-None-Match", self.etag[0].encode("ascii"))
        self.fetching = self.network.get(request)
        self.fetching.setProperty("query", query)
        self.pending.add(self.fetching)
        self.fetching.finished.connect(lambda reply=self.fetching: self._state_finished(reply))

    def send(self, action, **values):
        self._go(lambda: self._post({"action": action, **values}, self._action_finished))

    def _post(self, body, finished):
        reply = self.network.post(self.request("/api/v1/action"), json.dumps(body).encode("utf-8"))
        self.pending.add(reply)
        reply.finished.connect(lambda: finished(reply))

    def ask(self, action, **values):
        """Run `action` there and hand back its whole answer with `answered`, for actions that send more than a message."""
        self._go(lambda: self._post({"action": action, **values}, lambda reply: self._asked(action, reply)))

    def ask_then(self, action, then, **values):
        """Run `action` there and call then(ok, message, answer) with its whole answer, for requests that must be told
        apart, such as pictures asked for together."""
        def finished(reply):
            status, answer, problem = self._answer(reply)
            if problem or answer is None:
                then(False, problem or tr("{v0} did not answer.").format(v0=self.session["name"]), {})
            else:
                then(bool(answer.get("ok")) and status == 200, str(answer.get("message", "")), answer)
        self._go(lambda: self._post({"action": action, **values}, finished))

    def _asked(self, action, reply):
        status, answer, problem = self._answer(reply)
        if problem or answer is None:
            self.answered.emit(action, False, problem or tr("{v0} did not answer.").format(v0=self.session["name"]), {})
        else:
            self.answered.emit(action, bool(answer.get("ok")) and status == 200, str(answer.get("message", "")), answer)

    def browse(self, path, extensions=()):
        """Ask for the folders and files in `path` on the other computer; `browsed` says what is there."""
        self._go(lambda: self._post({"action": "browse", "path": path, "extensions": list(extensions)}, self._browse_finished))

    def _browse_finished(self, reply):
        _status, answer, problem = self._answer(reply)
        if problem or answer is None:
            self.browsed.emit(False, problem or tr("{v0} did not answer.").format(v0=self.session["name"]), {})
        else:
            listing = answer.get("listing")
            self.browsed.emit(bool(answer.get("ok")) and isinstance(listing, dict), str(answer.get("message", "")),
                              listing if isinstance(listing, dict) else {})

    def close(self):
        """Drop the requests still on their way, quietly, and delete this client once Qt is done with it."""
        for reply in self.pending:
            reply.finished.disconnect()
            reply.abort()
            reply.deleteLater()
        self.pending.clear()
        self.waiting.clear()
        self.greeting = None
        self.fetching = None
        self.again = False
        self.deleteLater()

    def _answer(self, reply):
        """(HTTP status, the answer as a dict or None, why it failed or "")."""
        self.pending.discard(reply)
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) or 0
        data = bytes(reply.readAll().data())
        reply.deleteLater()
        try:
            answer = json.loads(data.decode("utf-8")) if data else None
        except (UnicodeDecodeError, ValueError):
            answer = None
        if not isinstance(answer, dict):
            answer = None
        name = self.session["name"]
        if status == 401:
            return status, answer, tr("The pairing code for {v0} does not match. Copy it again from Settings → Remote access on that computer.").format(v0=name)
        if status == 429:
            return status, answer, tr("{v0} has had too many wrong pairing codes. Wait a few minutes and try again.").format(v0=name)
        if status and answer is not None:
            return status, answer, "" if status in (200, 409) else str(answer.get("error", ""))
        error = reply.error()
        if error == QNetworkReply.NetworkError.SslHandshakeFailedError:
            return status, None, tr("{v0} answered with a different certificate than before, so MediaFlo did not send it the pairing "
                                    "code. If MediaFlo was set up again there, remove the computer here and add it again.").format(v0=name)
        if error == QNetworkReply.NetworkError.ConnectionRefusedError:
            return status, None, tr("{v0} is not accepting connections. Check that MediaFlo is running there with Remote access turned on in its Settings.").format(v0=name)
        if error == QNetworkReply.NetworkError.HostNotFoundError:
            return status, None, tr("{v0} could not be found. Check its Tailscale name, and that Tailscale is connected on both computers.").format(v0=name)
        if error in (QNetworkReply.NetworkError.TimeoutError, QNetworkReply.NetworkError.OperationCanceledError):
            return status, None, tr("{v0} did not answer on port {v1}. Check that Remote access is turned on there and, on Windows, "
                                    "choose Allow through Windows Firewall in its Settings → Remote access.").format(v0=name, v1=self.session["port"])
        return status, None, reply.errorString() or tr("{v0} did not answer.").format(v0=name)

    def _state_finished(self, reply):
        self.fetching = None
        if self.again:
            QTimer.singleShot(0, self, self.fetch_state)
        query = reply.property("query") or ""
        tag = bytes(reply.rawHeader("ETag").data()).decode("latin-1").strip()
        sent = bytes(reply.request().rawHeader("If-None-Match").data()).decode("latin-1").strip()
        if reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) == 304:
            self.pending.discard(reply)
            reply.deleteLater()
            if sent and (sent, query) == self.etag:
                self.stateUnchanged.emit()
            else:
                # Told nothing changed without having asked: ask again, for the whole state.
                self.etag = ("", "")
                QTimer.singleShot(0, self, self.fetch_state)
            return
        status, answer, problem = self._answer(reply)
        self.etag = ("", "")
        if problem or answer is None or status != 200:
            self.failed.emit(problem or tr("{v0} did not answer.").format(v0=self.session["name"]))
        elif answer.get("api") != API:
            self.failed.emit(tr("{v0} runs a different version of MediaFlo. Update MediaFlo on both computers.").format(v0=self.session["name"]))
        else:
            self.etag = (tag, query)
            self.stateReceived.emit(answer)

    def _action_finished(self, reply):
        status, answer, problem = self._answer(reply)
        if problem or answer is None:
            self.actionFinished.emit(False, problem or tr("{v0} did not answer.").format(v0=self.session["name"]))
        else:
            self.actionFinished.emit(bool(answer.get("ok")) and status == 200, str(answer.get("message", "")))
