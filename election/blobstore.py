"""Storage for EC8B ward-form photos in Vercel Blob (the store connected to the Vercel project).

The Blob store is public, so a photo's address must never reach a browser: the portal keeps it in
the database and serves the picture itself, only to people allowed to see that ward."""
import io
import logging
import os

from PIL import Image, ImageOps

log = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 8 * 1024 * 1024     # what we accept from a browser
MAX_SIDE = 2200                        # pixels on the longest side: sharp enough to read every number
QUALITY = 82


class SheetError(Exception):
    """A problem to show the clerk in plain words."""


def prepare_photo(upload):
    """Check an uploaded picture and return clean JPEG bytes (rotated upright, location data removed)."""
    if upload.size > MAX_UPLOAD_BYTES:
        raise SheetError('That photo is too big. Please take it again at a lower quality.')
    try:
        image = Image.open(upload)
        image.load()
    except Exception:
        raise SheetError('Please choose a photo (JPG, PNG or WEBP).')
    if image.format not in ('JPEG', 'PNG', 'WEBP'):
        raise SheetError('Please choose a photo (JPG, PNG or WEBP).')
    image = ImageOps.exif_transpose(image).convert('RGB')    # exif_transpose fixes sideways phone photos
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    image.save(out, 'JPEG', quality=QUALITY, optimize=True)  # a fresh JPEG carries no EXIF/GPS
    return out.getvalue()


def _blob():
    if not os.environ.get('BLOB_READ_WRITE_TOKEN'):
        raise SheetError('Photo storage is not set up on this site yet.')
    from vercel.blob import sync
    return sync


def store(pathname, data):
    """Save bytes under a hard-to-guess name; returns (url, pathname)."""
    blob = _blob()
    try:
        result = blob.put_blob(pathname, data, access='public', content_type='image/jpeg',
                               add_random_suffix=True)
    except Exception:
        log.exception('Blob upload failed')
        raise SheetError('The photo could not be saved. Please try again.')
    return result.url, result.pathname


def fetch(url):
    """The bytes of a stored photo."""
    blob = _blob()
    try:
        return blob.get_blob(url, access='public').body
    except Exception:
        log.exception('Blob download failed')
        raise SheetError('The photo could not be loaded.')


def remove(url):
    """Delete a replaced photo; a failure only leaves an unused file behind."""
    try:
        _blob().delete_blob(url)
    except Exception:
        log.warning('Could not delete old blob %s', url)
