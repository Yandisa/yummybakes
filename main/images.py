"""Shrinks uploaded photos and saves them as WebP."""
import io
import logging
import os

from django.core.files.base import ContentFile
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

MAX_SIZE = (1200, 1200)
QUALITY = 82


def to_webp(source, max_size=MAX_SIZE, quality=QUALITY):
    """Return the image as a resized WebP file. Transparent backgrounds are kept."""
    # Phones store photos sideways plus a rotation note, which saving would drop
    img = ImageOps.exif_transpose(Image.open(source))
    has_transparency = img.mode in ('RGBA', 'LA') or 'transparency' in img.info
    img = img.convert('RGBA' if has_transparency else 'RGB')
    img.thumbnail(max_size, Image.LANCZOS)

    output = io.BytesIO()
    img.save(output, format='WEBP', quality=quality, method=6)
    base = os.path.splitext(os.path.basename(source.name))[0]
    return ContentFile(output.getvalue(), name=f"{base}.webp")


def convert_existing(model, field_name):
    """
    Convert photos that are already stored. The original files stay on disk as a backup.
    Missing or damaged files, and any that would not get smaller, are left as they are.
    """
    converted = 0
    for item in model.objects.exclude(**{field_name: ''}).exclude(**{f'{field_name}__isnull': True}):
        photo = getattr(item, field_name)
        if photo.name.lower().endswith('.webp'):
            continue
        try:
            with photo.storage.open(photo.name) as source:
                small = to_webp(source)
            if small.size >= photo.storage.size(photo.name):
                continue
            folder = os.path.dirname(photo.name)
            new_name = photo.storage.save(f'{folder}/{small.name}', small)
        except Exception as e:
            logger.warning(f"[IMAGES] Skipped {photo.name}: {e}")
            continue
        model.objects.filter(pk=item.pk).update(**{field_name: new_name})
        converted += 1
    return converted
