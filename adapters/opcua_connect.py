"""How we open an OPC UA connection: plain, with a login, and/or encrypted.

Real PLCs (CODESYS, TwinCAT, Siemens) usually refuse anonymous visitors and
often want the line encrypted. This file handles both, so the adapter and
tools/find_opcua_tags.py stay simple.

- Login: username + password. The password lives in plc_secrets.json (keep
  that file private; never put it on GitHub).
- Encryption ("security"): "auto" picks the strongest one the PLC offers
  (or name one, e.g. "Aes128Sha256RsaOaep,SignAndEncrypt"). We make our
  own certificate (an ID card for this program) in the pki/ folder the first
  time. The PLC must be told to trust it once (on CODESYS: Security Screen).
"""
import asyncio
import logging
import socket
from pathlib import Path

from asyncua.crypto.cert_gen import setup_self_signed_certificate
from asyncua.sync import Client, ThreadLoop
from asyncua import ua
from cryptography.x509.oid import ExtendedKeyUsageOID

logging.getLogger("asyncua").setLevel(logging.ERROR)  # hide chatty messages

ROOT = Path(__file__).parent.parent  # the plc-fence folder
PKI = ROOT / "pki"
APP_URI = "urn:plc-fence:client"


def _make_certificate():
    key, cert = PKI / "client_key.pem", PKI / "client_cert.der"
    if not cert.exists():
        PKI.mkdir(exist_ok=True)
        host = socket.gethostname()
        asyncio.run(setup_self_signed_certificate(
            key, cert, APP_URI, host,
            [ExtendedKeyUsageOID.CLIENT_AUTH],
            {"countryName": "CA", "organizationName": "plc-fence", "commonName": "plc-fence"},
        ))
        print(f"Made a new client certificate: {cert}")
    return key, cert


PREFERRED = ["Aes256Sha256RsaPss", "Aes128Sha256RsaOaep", "Basic256Sha256"]  # strongest first


def pick_security(url):
    """Ask the PLC which encryption it offers and pick the strongest one we support.
    Returns e.g. "Aes128Sha256RsaOaep,SignAndEncrypt"."""
    tloop = ThreadLoop()
    tloop.daemon = True
    tloop.start()
    try:
        endpoints = Client(url, timeout=4, tloop=tloop).connect_and_get_server_endpoints()
    except Exception as e:
        raise ConnectionError(f"Could not reach {url} to ask for its encryption options: {e}")
    finally:
        tloop.stop()
    offered = []
    for ep in endpoints:
        policy = ep.SecurityPolicyUri.split("#")[-1].replace("_", "")
        mode = ep.SecurityMode.name  # None_, Sign, SignAndEncrypt
        offered.append(f"{policy},{mode}")
    for mode in ["SignAndEncrypt", "Sign"]:
        for policy in PREFERRED:
            if f"{policy},{mode}" in offered:
                return f"{policy},{mode}"
    raise ConnectionError(f"{url} offers no encryption we support. It offers: {', '.join(offered)}")


def connect(url, username=None, password=None, security=None):
    """Open and return a connected OPC UA client. Raises ConnectionError with a plain reason."""
    # asyncua works on a background thread; "daemon" lets scripts exit cleanly.
    tloop = ThreadLoop()
    tloop.daemon = True
    tloop.start()
    client = Client(url, timeout=4, tloop=tloop)
    client.application_uri = APP_URI
    try:
        if username:
            client.set_user(username)
            client.set_password(password or "")
        if security == "auto":
            security = pick_security(url)
        if security:
            key, cert = _make_certificate()
            client.set_security_string(f"{security},{cert},{key}")
        client.connect()
    except Exception as e:
        tloop.stop()
        if type(e) is ConnectionError:  # already a plain-words message from pick_security
            raise
        reason = type(e).__name__
        hint = {
            "BadIdentityTokenInvalid": "the PLC wants a login (username/password).",
            "BadIdentityTokenRejected": "the PLC rejected the login method; try adding encryption (security).",
            "BadUserAccessDenied": "wrong username or password, or that user has no OPC UA rights.",
            "BadSecurityChecksFailed": "the PLC doesn't trust our certificate yet. Trust it on the PLC (CODESYS: Security Screen).",
            "BadCertificateUntrusted": "the PLC doesn't trust our certificate yet. Trust it on the PLC (CODESYS: Security Screen).",
        }.get(reason, "no answer. Is the PLC running, and are the address and port right?"
               if isinstance(e, (OSError, TimeoutError)) else (str(e) or reason))
        if reason == "BadIdentityTokenInvalid" and username and not security:
            hint = "the PLC won't accept a password over an unencrypted line. Add --secure (or 'security' in plc_settings.json)."
        if "No matching endpoints" in str(e):
            hint = f"the PLC doesn't offer that kind of connection ({e}). Use --secure / security 'auto'."
        raise ConnectionError(f"Could not connect to {url}: {reason}: {hint}")
    client._fence_tloop = tloop
    return client


def disconnect(client):
    try:
        client.disconnect()
    except Exception:
        pass
    client._fence_tloop.stop()


def find_variables(client, max_depth=12):
    """Walk the PLC's tree and return every variable as (path_parts, node).
    path_parts is the list of names from the top, e.g.
    ["DeviceSet", "CODESYS Control Win V3 x64", ..., "PLC_PRG", "pump_speed"].
    OPC UA's own built-in nodes (namespace 0) are skipped."""
    found, seen = [], set()

    def walk(node, parts):
        try:
            children = node.get_children()
        except Exception:
            return  # some folders can't be opened by this user; skip them
        for child in children:
            nid = child.nodeid
            if nid.NamespaceIndex == 0 or nid.to_string() in seen:
                continue
            seen.add(nid.to_string())
            try:
                name = child.read_browse_name().Name
                node_class = child.read_node_class()
            except Exception:
                continue
            if node_class == ua.NodeClass.Variable:
                found.append((parts + [name], child))
            elif len(parts) < max_depth:
                walk(child, parts + [name])

    walk(client.nodes.objects, [])
    return found
