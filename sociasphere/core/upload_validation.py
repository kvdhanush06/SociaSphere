import os
from io import BytesIO

from PIL import Image, UnidentifiedImageError

ALLOWED_IMAGE_FORMATS = {'JPEG', 'PNG', 'GIF', 'WEBP'}
ALLOWED_VIDEO_CONTENT_TYPES = {'video/mp4', 'video/webm'}
IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.gif', '.webp'}
ALLOWED_ATTACHMENT_EXTENSIONS = IMAGE_EXTENSIONS | {'.pdf', '.txt', '.zip'}

MAX_IMAGE_DIMENSION = 4096


def _settings():
    from django.conf import settings

    return settings


def _reset(fileobj):
    try:
        fileobj.seek(0)
    except (AttributeError, OSError, ValueError):
        pass


def sniff_image_format(uploaded_file):
    """Return the format Pillow actually decoded.

    The declared content type is chosen by whoever is uploading, so it cannot
    be what the decision is based on.
    """
    try:
        with Image.open(uploaded_file) as image:
            image_format = (image.format or '').upper()
            width, height = image.size
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValueError('Upload a valid image file.') from exc
    finally:
        _reset(uploaded_file)

    if image_format not in ALLOWED_IMAGE_FORMATS:
        raise ValueError('Images must be JPEG, PNG, GIF or WebP.')
    if width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
        raise ValueError('Images must be no larger than 4096 by 4096 pixels.')
    return image_format


def validate_image_upload(uploaded_file):
    """Check size and format, then re-encode so EXIF does not survive.

    Decoding and writing the image back out is what strips GPS and device
    metadata, and it also drops whatever a decoder ignored and left behind in
    the byte stream, which is how one file manages to be a valid image and
    something else at the same time.
    """
    if not uploaded_file:
        return

    limit = _settings().MAX_IMAGE_BYTES
    if uploaded_file.size > limit:
        raise ValueError('Images must be %d MB or smaller.' % (limit // 1024 // 1024))

    image_format = sniff_image_format(uploaded_file)
    _reset(uploaded_file)

    try:
        with Image.open(uploaded_file) as image:
            image.load()
            cleaned = image.convert('RGBA' if image.mode in ('RGBA', 'LA', 'P') else 'RGB')
        buffer = BytesIO()
        if image_format == 'JPEG':
            cleaned.save(buffer, format='JPEG', quality=90, optimize=True)
        else:
            cleaned.save(buffer, format=image_format)
        buffer.seek(0)
        payload = buffer.getvalue()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValueError('Upload a valid image file.') from exc

    try:
        uploaded_file.open('wb')
        uploaded_file.write(payload)
    except (AttributeError, OSError, ValueError) as exc:
        raise ValueError('That image could not be processed.') from exc
    finally:
        _reset(uploaded_file)


def validate_video_upload(uploaded_file):
    if not uploaded_file:
        return
    limit = _settings().MAX_VIDEO_BYTES
    if uploaded_file.size > limit:
        raise ValueError('Videos must be %d MB or smaller.' % (limit // 1024 // 1024))

    if getattr(uploaded_file, 'content_type', '') not in ALLOWED_VIDEO_CONTENT_TYPES:
        raise ValueError('Upload an MP4 or WebM video.')

    content_type = getattr(uploaded_file, 'content_type', '')
    head = uploaded_file.read(4096)
    _reset(uploaded_file)

    is_mp4 = content_type == 'video/mp4' and len(head) >= 12 and head[4:8] == b'ftyp'
    is_webm = (
        content_type == 'video/webm'
        and head.startswith(b'\x1aE\xdf\xa3')
        and b'webm' in head.lower()
    )
    if not (is_mp4 or is_webm):
        raise ValueError('That file is not a valid MP4 or WebM video.')


def validate_attachment(uploaded_file):
    """Allowlist by extension, then verify the bytes of anything image-like.

    Returns the sanitised filename to store alongside the file.
    """
    limit = _settings().MAX_ATTACHMENT_BYTES
    if uploaded_file.size > limit:
        raise ValueError(
            'Attachments must be %d MB or smaller.' % (limit // 1024 // 1024)
        )

    extension = os.path.splitext(uploaded_file.name or '')[1].lower()
    if extension not in ALLOWED_ATTACHMENT_EXTENSIONS:
        raise ValueError('That file type cannot be attached.')

    if extension in IMAGE_EXTENSIONS:
        sniff_image_format(uploaded_file)
        _reset(uploaded_file)

    from django.utils.text import get_valid_filename

    return get_valid_filename(uploaded_file.name or 'attachment')[:200] or 'attachment'
