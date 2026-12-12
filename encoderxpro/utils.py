"""
Shared Utilities: Formatting, Sanitization, SSRF URL Validation, and Task Paths
"""

import ipaddress
import os
import re
import socket
import uuid
from urllib.parse import urlparse


def generate_task_id() -> str:
    return f"EXP-{uuid.uuid4().hex[:8].upper()}"


def humanbytes(size: float) -> str:
    if not size or size <= 0:
        return "0 B"
    n = 0
    units = ("B", "KB", "MB", "GB", "TB", "PB")
    val = float(size)
    while val >= 1024 and n < len(units) - 1:
        val /= 1024.0
        n += 1
    return f"{val:.2f} {units[n]}"


def time_formatter(seconds: float) -> str:
    sec = int(max(0, seconds))
    days, rem = divmod(sec, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if secs or not parts:
        parts.append(f"{secs}s")
    return " ".join(parts)


def sanitize_filename(name: str, default: str = "video.mkv") -> str:
    if not name:
        return default
    name = os.path.basename(name.strip())
    # Remove control chars and Windows/POSIX unsafe characters
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    name = name.strip(" .")
    return name[:200] if name else default


def sanitize_metadata(value: str, max_len: int = 250) -> str:
    if not value:
        return ""
    cleaned = re.sub(r"[\x00-\x1f\x7f]", " ", str(value)).strip()
    return cleaned[:max_len]


def is_private_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_ddl_url(url: str) -> tuple[bool, str]:
    """
    Validate HTTP/HTTPS URL and block SSRF access to localhost or private/internal networks.
    Returns (is_valid, reason_or_normalized_url).
    """
    if not url or not isinstance(url, str):
        return False, "Empty URL."
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False, "Only http:// and https:// URLs are supported."
    if not parsed.hostname:
        return False, "Invalid URL hostname."

    host = parsed.hostname.lower()
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        return False, "Access to localhost or internal domains is blocked."

    try:
        # Check literal IP first
        try:
            if is_private_ip(host):
                return False, "Access to private or loopback IP addresses is blocked."
            return True, url
        except ValueError:
            pass

        # Resolve DNS and verify all returned IPs are public
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
        if not infos:
            return False, "Could not resolve hostname."
        for info in infos:
            ip_addr = info[4][0]
            if is_private_ip(ip_addr):
                return False, f"Hostname resolves to blocked internal IP ({ip_addr})."
    except socket.gaierror:
        return False, "DNS resolution failed for hostname."
    except Exception as e:
        return False, f"URL validation error: {e}"

    return True, url
