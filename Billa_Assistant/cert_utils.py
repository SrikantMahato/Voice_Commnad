"""
Self-signed HTTPS certificate generator for local Wi-Fi / mobile Chrome mic access.
Automatically includes 127.0.0.1, localhost, and all current LAN IPv4 addresses in SAN.
"""
from __future__ import annotations

import datetime
import ipaddress
import os
import socket
from typing import List, Tuple

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CERT_PATH = os.path.join(BASE_DIR, "billa_cert.pem")
KEY_PATH = os.path.join(BASE_DIR, "billa_key.pem")
META_PATH = os.path.join(BASE_DIR, "billa_cert_ips.txt")


def get_lan_ipv4_addresses() -> List[str]:
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            ips.add(ip)
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127."):
                ips.add(ip)
    except Exception:
        pass
    return sorted(ips)


def ensure_https_cert(
    cert_path: str = CERT_PATH,
    key_path: str = KEY_PATH,
    meta_path: str = META_PATH,
) -> Tuple[str, str, List[str]]:
    """Ensure a valid self-signed HTTPS cert exists covering all current LAN IPs."""
    lan_ips = get_lan_ipv4_addresses()
    expected_signature = ",".join(lan_ips)

    if os.path.exists(cert_path) and os.path.exists(key_path) and os.path.exists(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                saved_sig = f.read().strip()
            if saved_sig == expected_signature:
                return cert_path, key_path, lan_ips
        except Exception:
            pass

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "IN"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Billa Smart Home"),
        x509.NameAttribute(NameOID.COMMON_NAME, "billa.local"),
    ])

    san_entries: List[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.DNSName("billa.local"),
        x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
    ]
    for ip in lan_ips:
        try:
            san_entries.append(x509.IPAddress(ipaddress.IPv4Address(ip)))
        except ValueError:
            pass

    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .sign(key, hashes.SHA256())
    )

    with open(key_path, "wb") as f:
        f.write(
            key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )

    with open(cert_path, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))

    with open(meta_path, "w", encoding="utf-8") as f:
        f.write(expected_signature)

    return cert_path, key_path, lan_ips
