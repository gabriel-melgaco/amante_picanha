import hashlib
import io
import uuid
from dataclasses import dataclass

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from PIL import Image, UnidentifiedImageError

ALLOWED_FORMATS = {
    "JPEG": ("image/jpeg", "jpg"),
    "PNG": ("image/png", "png"),
    "WEBP": ("image/webp", "webp"),
}


class ImageValidationError(Exception):
    pass


class StorageUnavailable(Exception):
    pass


class ImageNotFound(Exception):
    pass


@dataclass(frozen=True)
class ImageInfo:
    data: bytes
    content_type: str
    extension: str
    width: int
    height: int
    sha256: str


def _limit(name, default):
    return int(getattr(settings, name, default))


def validate_image(uploaded):
    max_bytes = _limit("PRODUCTS_IMAGE_MAX_BYTES", 10 * 1024 * 1024)
    max_dimension = _limit("PRODUCTS_IMAGE_MAX_DIMENSION", 8000)
    max_pixels = _limit("PRODUCTS_IMAGE_MAX_PIXELS", 48_000_000)

    size = getattr(uploaded, "size", None)
    if size is not None and size > max_bytes:
        raise ImageValidationError("A imagem deve ter no máximo 10 MB.")

    data = uploaded.read()
    if not data:
        raise ImageValidationError("Envie um arquivo de imagem.")
    if len(data) > max_bytes:
        raise ImageValidationError("A imagem deve ter no máximo 10 MB.")

    try:
        with Image.open(io.BytesIO(data)) as probe:
            detected = probe.format
            width, height = probe.size
            animated = bool(getattr(probe, "is_animated", False))
            probe.verify()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise ImageValidationError(
            "Envie uma imagem JPEG, PNG ou WebP válida."
        )
    except Image.DecompressionBombError:
        raise ImageValidationError("As dimensões da imagem são muito grandes.")

    if detected not in ALLOWED_FORMATS:
        raise ImageValidationError("Envie uma imagem JPEG, PNG ou WebP.")
    if animated:
        raise ImageValidationError("Imagens animadas não são aceitas.")
    if width < 1 or height < 1:
        raise ImageValidationError("As dimensões da imagem são inválidas.")
    if width > max_dimension or height > max_dimension:
        raise ImageValidationError(
            "Cada lado da imagem deve ter no máximo 8000 pixels."
        )
    if width * height > max_pixels:
        raise ImageValidationError(
            "A imagem deve ter no máximo 48 megapixels."
        )

    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            if image.format != detected:
                raise ImageValidationError("Formato de imagem inconsistente.")
            width, height = image.size
    except ImageValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise ImageValidationError(
            "Envie uma imagem JPEG, PNG ou WebP válida."
        )
    except Image.DecompressionBombError:
        raise ImageValidationError("As dimensões da imagem são muito grandes.")

    content_type, extension = ALLOWED_FORMATS[detected]
    return ImageInfo(
        data=data,
        content_type=content_type,
        extension=extension,
        width=width,
        height=height,
        sha256=hashlib.sha256(data).hexdigest(),
    )


def save_image(info):
    key = f"products/{uuid.uuid4().hex}.{info.extension}"
    try:
        saved = default_storage.save(key, ContentFile(info.data))
    except Exception as exc:
        raise StorageUnavailable("storage write failed") from exc
    return saved


def delete_image_best_effort(key):
    try:
        default_storage.delete(key)
    except Exception:
        # The storage is external to the DB transaction; a failed cleanup is
        # reported by the caller as an uncertain write, never hidden.
        pass


def open_image(key):
    try:
        return default_storage.open(key, "rb")
    except FileNotFoundError as exc:
        raise ImageNotFound("image missing") from exc
    except Exception as exc:
        raise StorageUnavailable("storage read failed") from exc
