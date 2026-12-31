"""Optional packaged fonts for self-contained audit HTML."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Tuple

_ASSETS = Path(__file__).resolve().parents[2] / "inbound" / "ui" / "assets" / "fonts"

_FONT_FILES = {
    "besley": _ASSETS / "Besley-Regular.woff2",
    "public_sans": _ASSETS / "PublicSans-Regular.woff2",
}


def audit_font_css() -> Tuple[str, str]:
    """Return embedded @font-face CSS and a typography note for methodology."""
    if not all(path.is_file() for path in _FONT_FILES.values()):
        return (
            "",
            "Typography uses system fallbacks; Besley and Public Sans are not packaged "
            "at adapters/inbound/ui/assets/fonts/.",
        )
    besley = base64.b64encode(_FONT_FILES["besley"].read_bytes()).decode("ascii")
    public = base64.b64encode(_FONT_FILES["public_sans"].read_bytes()).decode("ascii")
    css = (
        "@font-face{font-family:'Besley';src:url(data:font/woff2;base64,"
        + besley
        + ") format('woff2');font-weight:400 700;font-style:normal;}"
        "@font-face{font-family:'Public Sans';src:url(data:font/woff2;base64,"
        + public
        + ") format('woff2');font-weight:400 600;font-style:normal;}"
    )
    return css, "Typography uses packaged Besley and Public Sans from the application assets."