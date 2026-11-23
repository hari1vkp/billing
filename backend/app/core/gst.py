import re
from typing import Literal

GstType = Literal["regular", "composition", "sez", "overseas"]
GSTIN_PATTERN = re.compile(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]")


def normalize_gstin(value: str | None) -> str | None:
    value = (value or "").strip().upper()
    if value and not GSTIN_PATTERN.fullmatch(value):
        raise ValueError("Enter a valid 15-character GSTIN.")
    return value or None


def collects_gst(registered: bool | None, gst_type: str | None) -> bool:
    return bool(registered and gst_type != "composition")
