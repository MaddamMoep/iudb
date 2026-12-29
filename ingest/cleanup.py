"""Store pasted texts as differences to a similar one (see core/cleanup.py, ingest/textdelta.py).

Pastes arrive and are saved in full; only this daily task repacks them, so nothing here can
delay or lose a paste.
"""

from itertools import batched

from django.db.models import Q
from django.db.models.functions import Length

from core.cleanup import cleanup_task

from .textdelta import Base, decode

PACK_MIN_CHARS = 512  # shorter texts gain nothing


@cleanup_task("texts", "Eingefügte Texte platzsparend ablegen", done="umgepackt", planned="würde umpacken")
def pack_texts(now, dry_run):
    from .models import Paste, TextBase

    waiting = (
        Paste.objects.filter(text_base=None)
        .annotate(plain_length=Length("text_plain"))
        .filter(Q(text_zlib__isnull=False) | Q(plain_length__gte=PACK_MIN_CHARS))
    )
    if dry_run:
        return waiting.count()
    # Lists of the same page and member are the most similar ones.
    pks = list(waiting.order_by("parser_key", "submitted_by_id", "pk").values_list("pk", flat=True))
    packed, group, current = 0, None, None
    for chunk in batched(pks, 50):
        pastes = Paste.objects.defer("result").in_bulk(chunk)
        for paste in (pastes[pk] for pk in chunk if pk in pastes):
            if group != (paste.parser_key, paste.submitted_by_id):
                group = (paste.parser_key, paste.submitted_by_id)
                current = _latest_base(*group)
            current, done = _pack(paste, current)
            packed += done
    TextBase.objects.filter(pastes=None).delete()
    return packed


def _latest_base(parser_key, member_id):
    from .models import Paste

    last = (
        Paste.objects.filter(parser_key=parser_key, submitted_by_id=member_id, text_base__isnull=False)
        .select_related("text_base")
        .order_by("-pk")
        .first()
    )
    return _cut(last.text_base) if last else None


def _cut(row):
    text = row.text
    return row, text, Base(text)


def _pack(paste, current):
    """Replace the text of ``paste`` by its differences to ``current``, or to a new base made of
    this text if they are not much alike. Returns the base to go on with and whether it worked."""
    from .models import Paste, TextBase, compress_text

    text = paste.raw_text
    full = compress_text(text)
    delta = current[2].encode(text) if current else None
    if delta is None or len(delta) > len(full) / 2:
        current = _cut(TextBase.objects.create(text_zlib=full))
        delta = current[2].encode(text)
    if decode(current[1], delta) != text:
        return current, False  # must not happen; the full text stays
    # The hash guards against a text replaced in the meantime.
    changed = Paste.objects.filter(pk=paste.pk, sha256=paste.sha256, text_base=None).update(
        text_plain="", text_zlib=delta, text_base=current[0]
    )
    return current, bool(changed)
