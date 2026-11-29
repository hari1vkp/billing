"""Small, embedded raster logos; invoice generation never fetches a URL or file."""
import base64
import binascii
import io
import warnings

from PIL import Image, UnidentifiedImageError

MAX_LOGO_URL = 200_000


def normalize_logo(value: str | None) -> str | None:
    if not value:
        return None
    if len(value) > 2_800_000 or not value.startswith(("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/webp;base64,")):
        raise ValueError("Choose a PNG, JPEG or WebP logo smaller than 2 MB.")
    try:
        raw = base64.b64decode(value.split(",", 1)[1], validate=True)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError("Logo must be smaller than 2 MB.")
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as image:
                if image.format not in {"PNG", "JPEG", "WEBP"} or image.width * image.height > 4_000_000:
                    raise ValueError("Choose a raster logo with no more than 4 million pixels.")
                image.thumbnail((480, 240))
                image = image.convert("RGBA")
                output = io.BytesIO()
                image.save(output, format="PNG", optimize=True)
        result = "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")
        if len(result) > MAX_LOGO_URL:
            raise ValueError("Logo is too detailed. Choose a simpler or smaller image.")
        return result
    except (binascii.Error, OSError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError("The logo image could not be read. Choose a valid PNG, JPEG or WebP.") from exc


def embedded_logo(value: str | None) -> bytes | None:
    # Legacy remote URLs stay in the database, but documents never dereference them.
    if not value or not value.startswith("data:image/"):
        return None
    try:
        normalized = normalize_logo(value)
        return base64.b64decode(normalized.split(",", 1)[1]) if normalized else None
    except ValueError:
        return None


def business_initials(name: str) -> str:
    return "".join(word[0] for word in name.split()[:2]).upper() or "B"
