import os
import logging

from django.conf import settings
from django.core.files.storage import default_storage

logger = logging.getLogger(__name__)

THUMBNAIL_WIDTHS = {'thumb': 200, 'medium': 640, 'large': 1280}


def variant_name(filename, variant):
    base, extension = os.path.splitext(filename)
    return '%s.%s%s' % (base, variant, extension)


def make_variants(field_file, variant):
    """Width-preserving resize for an already-validated image.

    Returns the stored variant name, or None when the source is not something
    Pillow can open. Variants are best effort: a post with no thumbnail still
    renders through the original file.
    """
    from PIL import Image, UnidentifiedImageError

    if not field_file:
        return None
    width = THUMBNAIL_WIDTHS.get(variant)
    if not width:
        return None

    variant_path = variant_name(field_file.name, variant)
    if default_storage.exists(variant_path):
        return variant_path

    try:
        with Image.open(field_file) as image:
            image.load()
            if image.mode not in ('RGB', 'RGBA'):
                image = image.convert('RGBA' if 'transparency' in image.info else 'RGB')
            if image.width <= width:
                with default_storage.open(variant_path, 'wb') as output:
                    image.save(output, format=image.format or 'JPEG')
                return variant_path
            resize_ratio = width / float(image.width)
            resized_image = image.resize(
                (width, max(1, int(image.height * resize_ratio))),
                Image.LANCZOS,
            )
            image_format = (
                image.format if image.format in ('PNG', 'GIF', 'WEBP') else 'JPEG'
            )
            with default_storage.open(variant_path, 'wb') as output:
                resized_image.save(output, format=image_format)
    except (UnidentifiedImageError, OSError, ValueError):
        return None
    finally:
        # Pillow does not own or close a file object supplied by Django's
        # FieldFile. Close it here so Windows can replace/delete the source.
        try:
            field_file.close()
        except (AttributeError, OSError, ValueError):
            pass
    return variant_path


def delete_variants(name):
    if not name:
        return
    base, extension = os.path.splitext(name)
    for variant in THUMBNAIL_WIDTHS:
        variant_path = '%s.%s%s' % (base, variant, extension)
        try:
            if default_storage.exists(variant_path):
                default_storage.delete(variant_path)
        except Exception:
            logger.exception('Failed to delete stored media variant %s', variant_path)
            raise


def delete_file(target):
    """Remove a stored file and any variants generated from it.

    Takes either a FieldFile or a plain name, because the callers that already
    collected the paths before deleting a row only have the string.
    """
    name = getattr(target, 'name', target)
    if not name:
        return
    delete_variants(name)
    try:
        default_storage.delete(name)
    except Exception:
        logger.exception('Failed to delete stored media file %s', name)
        raise


def absolute_media_url(path):
    """MEDIA may live on a separate host (CDN, S3), so URLs are not always local."""
    if not path:
        return ''
    if getattr(settings, 'MEDIA_HOST', ''):
        return '%s%s' % (settings.MEDIA_HOST, path)
    return path
