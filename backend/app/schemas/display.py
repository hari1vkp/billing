"""Schemas for the customer-facing display relay.

The display is shown to customers, so ``DisplayData`` is a strict allow-list:
unknown fields are rejected by FastAPI with a 422 instead of being relayed.
That keeps tenant/customer data from leaking onto a public screen just because
a caller added an extra key to the JSON body.
"""

from __future__ import annotations

import re
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator

# A display code is a bearer capability for the public socket. Keep it
# uppercase and free of look-alike characters so it is easy to read out.
DISPLAY_CODE_PATTERN = re.compile(r"^[A-HJ-NP-Z2-9]{4,32}$")

_SAFE_DATA_IMAGE_PREFIXES = (
    "data:image/png;base64,",
    "data:image/jpeg;base64,",
    "data:image/webp;base64,",
    "data:image/gif;base64,",
)


class DisplayItem(BaseModel):
    """One cart line as shown to the customer."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    quantity: float = Field(gt=0, le=100_000)
    total: float = Field(ge=0, le=1_000_000_000)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Item name cannot be blank")
        return value


class DisplayData(BaseModel):
    """The customer-safe payload relayed to a display.

    Every field here is intentional. Anything outside this model is rejected.
    """

    model_config = ConfigDict(extra="forbid")

    shop_name: str = Field(min_length=1, max_length=200)
    logo_url: str | None = Field(default=None, max_length=200_000)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    items: list[DisplayItem] | None = Field(default=None, max_length=200)
    item_count: float | None = Field(default=None, ge=0, le=20_000_000)
    discount: float | None = Field(default=None, ge=0, le=1_000_000_000)
    gst: float | None = Field(default=None, ge=0, le=1_000_000_000)
    total: float | None = Field(default=None, ge=0, le=1_000_000_000)
    upi_uri: str | None = Field(default=None, max_length=2048)
    qr_matrix: list[str] | None = Field(default=None, max_length=177)
    upi_amount: float | None = Field(default=None, ge=0, le=1_000_000_000)
    invoice_number: str | None = Field(default=None, max_length=60)
    amount_paid: float | None = Field(default=None, ge=0, le=1_000_000_000)
    # Epoch milliseconds. Kept as an integer so the display never has to guess
    # whether it received seconds or milliseconds.
    reset_at: int | None = Field(default=None, ge=0, le=9_999_999_999_999)

    @field_validator("shop_name")
    @classmethod
    def normalize_shop_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("shop_name cannot be blank")
        return value

    @field_validator("logo_url")
    @classmethod
    def validate_logo_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if value.startswith("/"):
            return value
        if value.startswith("data:image/"):
            if not value.startswith(_SAFE_DATA_IMAGE_PREFIXES):
                raise ValueError(
                    "logo_url data URIs must be base64 PNG, JPEG, WebP or GIF"
                )
            return value
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(
                "logo_url must be an http(s) URL, a root-relative path, or a raster data URL"
            )
        return value

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", value):
            raise ValueError("currency must be a three-letter ISO 4217 code")
        return value

    @field_validator("upi_uri")
    @classmethod
    def validate_upi_uri(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value.startswith("upi://pay?"):
            raise ValueError("upi_uri must be a upi://pay payment URI")
        if any(char.isspace() for char in value):
            raise ValueError("upi_uri must not contain whitespace")
        return value

    @field_validator("qr_matrix")
    @classmethod
    def validate_qr_matrix(cls, rows: list[str] | None) -> list[str] | None:
        if rows is not None and (not rows or any(len(row) != len(rows) or set(row) - {"0", "1"} for row in rows)):
            raise ValueError("qr_matrix must be a square binary matrix")
        return rows

    @field_validator("invoice_number")
    @classmethod
    def normalize_invoice_number(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    def relay_data(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)


class DisplayPushRequest(BaseModel):
    """Body of ``POST /pos/display/push``."""

    model_config = ConfigDict(extra="forbid")

    display_code: str = Field(min_length=4, max_length=32)
    state: Literal["idle", "cart", "payment_qr", "paid"]
    data: DisplayData

    @field_validator("display_code")
    @classmethod
    def normalize_display_code(cls, value: str) -> str:
        value = value.strip().upper()
        if not DISPLAY_CODE_PATTERN.fullmatch(value):
            raise ValueError("Invalid display code")
        return value


class DisplayPushResponse(BaseModel):
    connected_clients: int


class DisplaySessionResponse(BaseModel):
    display_code: str
    url: str
    connected_clients: int
    pairing_matrix: list[str] | None = None
