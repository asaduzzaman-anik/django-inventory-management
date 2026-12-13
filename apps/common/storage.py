"""Cloudinary storage for uploaded images, used when CLOUDINARY_URL is set.

The stored name keeps Django's form, such as ``products/chair_a1b2c3d4.jpg``. Its
Cloudinary public id is the name without the extension, and URLs are built
locally, so reading an image URL makes no API call.
"""

import posixpath
import secrets

import cloudinary
import cloudinary.uploader
import cloudinary.utils
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


def _split(name):
    public_id, ext = posixpath.splitext(name.replace("\\", "/"))
    return public_id, ext.lstrip(".").lower()


@deconstructible
class CloudinaryMediaStorage(Storage):
    def _save(self, name, content):
        public_id, _ = _split(name)
        content.seek(0)
        result = cloudinary.uploader.upload(
            content,
            public_id=public_id,
            resource_type="image",
            overwrite=False,
            unique_filename=False,
            use_filename=False,
        )
        return f"{result['public_id']}.{result['format']}"

    def get_available_name(self, name, max_length=None):
        # A random suffix makes names unique without asking Cloudinary first.
        public_id, ext = _split(name)
        directory, base = posixpath.split(public_id)
        suffix = secrets.token_hex(4)
        if max_length is not None:
            room = max_length - len(directory) - len(ext) - len(suffix) - 3
            base = base[: max(room, 1)]
        candidate = posixpath.join(directory, f"{base}_{suffix}")
        return f"{candidate}.{ext}" if ext else candidate

    def exists(self, name):
        return False

    def delete(self, name):
        if name:
            public_id, _ = _split(name)
            cloudinary.uploader.destroy(public_id, resource_type="image", invalidate=True)

    def url(self, name):
        public_id, ext = _split(name)
        url, _ = cloudinary.utils.cloudinary_url(public_id, format=ext or None, secure=True)
        return url

    def size(self, name):
        raise NotImplementedError("Cloudinary storage does not report file sizes.")

    def open(self, name, mode="rb"):
        raise NotImplementedError("Cloudinary files are served by URL, not opened locally.")
