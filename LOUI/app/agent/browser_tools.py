"""Safe browser entry point for opening ordinary public websites."""

from __future__ import annotations

import ipaddress
import webbrowser
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from app.agent.tools import ToolRegistry, ToolSpec
from app.intelligence.types import ToolDefinition
from app.security.permissions import PermissionTier

BrowserOpener = Callable[[str], bool]


def _validate_public_url(raw_url: str) -> str:
    url = raw_url.strip()
    if len(url) > 2048:
        raise ValueError("URL is too long.")
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Only http and https website addresses are allowed.")
    if not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Enter a normal website address without embedded credentials.")
    host = parsed.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
        raise ValueError("Local network addresses are not allowed.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and (
        address.is_private or address.is_loopback or address.is_link_local
        or address.is_reserved or address.is_multicast or address.is_unspecified
    ):
        raise ValueError("Private or local network addresses are not allowed.")
    return url


def register_browser_tools(
    registry: ToolRegistry,
    *,
    opener: BrowserOpener | None = None,
) -> None:
    """Register a tool that opens a validated public URL in the default browser."""
    open_url = opener or webbrowser.open

    def open_website(args: dict[str, Any]) -> str:
        url = _validate_public_url(args["url"])
        if not open_url(url):
            raise RuntimeError("The default browser did not accept the website address.")
        return f"Opened {url} in the default browser."

    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="open_website",
            description=(
                "Open a public http or https website in the user's default browser. "
                "Do not use this to enter passwords, submit forms, make purchases, "
                "or perform account actions."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "A public http or https website URL.",
                    }
                },
                "required": ["url"],
                "additionalProperties": False,
            },
        ),
        handler=open_website,
        tier=PermissionTier.LOW_IMPACT,
    ))
