import hashlib
import zlib

from django.conf import settings
from django.db import models

from .textdelta import decode


def normalize_text(text: str) -> str:
    """Normalize line endings. Otherwise the raw text is left unchanged."""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# Texts of at least this size (UTF-8 bytes) are stored zlib-compressed. That hits the API JSON
# exports (80-330 KB, about 10x smaller compressed) and keeps ordinary page copies readable.
COMPRESS_MIN_BYTES = 8 * 1024


def compress_text(text: str) -> bytes:
    return zlib.compress(text.encode("utf-8"), 9)


def decompress_text(data) -> str:
    # PostgreSQL returns memoryview for binary fields.
    return zlib.decompress(bytes(data)).decode("utf-8")


class TextBase(models.Model):
    """A full text that similar pastes refer to: they store only their differences to it.

    A copy of its own, not a paste, so deleting a paste never affects another one. Written and
    removed only by ``ingest/cleanup.py``."""

    text_zlib = models.BinaryField("Text (komprimiert)", editable=False)

    class Meta:
        verbose_name = "Grundtext"
        verbose_name_plural = "Grundtexte"

    def __str__(self):
        return f"Grundtext #{self.pk}"

    @property
    def text(self) -> str:
        return decompress_text(self.text_zlib)


class Paste(models.Model):
    """A pasted text. Always stored raw so it can be re-parsed after parser changes
    (the game is in alpha).

    Read and write the text through ``raw_text``. Large texts are kept compressed in
    ``text_zlib`` (see ``COMPRESS_MIN_BYTES``), small ones as plain text in ``text_plain``;
    ``save()`` decides. Later ``manage.py cleanup`` replaces both by the differences to a
    ``text_base`` in ``text_zlib``. The text itself is never shortened or dropped.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "wartet"
        OK = "ok", "erkannt"
        PARTIAL = "partial", "teilweise erkannt"
        UNRECOGNIZED = "unrecognized", "nicht erkannt"
        ERROR = "error", "Fehler"

    text_plain = models.TextField("Text", blank=True, db_column="raw_text")
    text_zlib = models.BinaryField("Text (komprimiert)", null=True, blank=True, editable=False)
    # Set: text_zlib holds the differences to this text (see textdelta.py), not the text itself.
    text_base = models.ForeignKey(
        TextBase, on_delete=models.PROTECT, null=True, blank=True, editable=False, related_name="pastes"
    )
    sha256 = models.CharField(max_length=64, db_index=True, editable=False)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="pastes"
    )
    # The admin who pasted it while acting for ``submitted_by`` (``accounts/acting.py``).
    entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name="+"
    )
    submitted_at = models.DateTimeField(auto_now_add=True, db_index=True)

    parser_key = models.CharField("Parser", max_length=50, blank=True, db_index=True)
    parser_version = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.PENDING, db_index=True)
    message = models.CharField(max_length=500, blank=True)
    record_count = models.PositiveIntegerField("Datensätze", default=0)
    result = models.JSONField(default=list, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "eingefügter Text"
        verbose_name_plural = "eingefügte Texte"
        ordering = ["-submitted_at"]

    def __str__(self):
        return f"#{self.pk} {self.parser_key or '?'} ({self.get_status_display()})"

    def save(self, *args, **kwargs):
        if self.text_zlib is None:  # new or replaced text; a compressed one stays as it is
            text = normalize_text(self.text_plain)
            self.sha256 = text_hash(text)
            if len(text.encode("utf-8")) >= COMPRESS_MIN_BYTES:
                self.text_plain, self.text_zlib, self._text_cache = "", compress_text(text), text
            else:
                self.text_plain = text
        super().save(*args, **kwargs)

    @property
    def raw_text(self) -> str:
        if self.text_zlib is None:
            return self.text_plain
        if getattr(self, "_text_cache", None) is None:
            if self.text_base_id is None:
                self._text_cache = decompress_text(self.text_zlib)
            else:
                self._text_cache = decode(self.text_base.text, bytes(self.text_zlib))
        return self._text_cache

    @raw_text.setter
    def raw_text(self, value: str):
        self.text_plain, self.text_zlib, self.text_base, self._text_cache = value, None, None, None

    @property
    def is_compressed(self) -> bool:
        return self.text_zlib is not None

    @property
    def preview(self):
        first = next((line.strip() for line in self.raw_text.splitlines() if line.strip()), "")
        return first[:120]
