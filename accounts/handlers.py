"""Applies game pages to members: alliance list to in-game ranks, Genetik to the gravity range."""

from django.urls import reverse

from core.models import SiteSettings
from ingest.handlers import Outcome, handles

from .models import AuditEvent, User


def _may_set(submitter: User, user: User, rank: str) -> bool:
    """Admins may set any rank. HP/HC only for members they may edit, and only below their own rank."""
    if submitter.is_alliance_admin:
        return True
    return submitter.can_edit_member(user) and User(game_rank=rank).rank_level < submitter.rank_level


@handles("alliance_members")
def save_alliance_members(record, paste):
    submitter = paste.submitted_by
    url = reverse("member_list")
    if submitter is None or not submitter.can_manage_members:
        return Outcome("skipped", "Ränge übernehmen nur Admin, HP und HC. Der Text ist gespeichert.", url)

    data = record.data
    when = paste.submitted_at
    listed = {m["name"].lower(): m for m in data["members"]}
    changed, removed, denied = [], [], []

    for user in User.objects.all():
        entry = listed.get(user.username.lower())
        if entry is not None:
            rank = entry["rank"]
            if not rank:
                continue  # unknown rank label: leave as it is
        elif data.get("complete") and user.game_rank:
            rank = ""  # no longer in the alliance list
        else:
            continue
        if user.game_rank == rank:
            continue
        if user.game_rank_updated_at and user.game_rank_updated_at > when:
            continue  # newer information exists (later paste or manual change)
        if not _may_set(submitter, user, rank):
            denied.append(user.username)
            continue
        user.set_game_rank(rank, when)
        user.save(update_fields=["game_rank", "game_rank_updated_at"])
        label = user.get_game_rank_display() if rank else "kein Rang"
        (changed if rank else removed).append(f"{user.username} → {label}")

    known = {u.lower() for u in User.objects.values_list("username", flat=True)}
    without_account = [m["name"] for m in data["members"] if m["name"].lower() not in known]

    site = SiteSettings.load()
    if submitter.is_alliance_admin and data.get("tag") and not site.alliance_tag:
        site.alliance_tag = data["tag"][: SiteSettings._meta.get_field("alliance_tag").max_length]
        site.alliance_name = data.get("name") or site.alliance_name
        site.save()

    parts = []
    if changed:
        parts.append("Ränge: " + ", ".join(changed))
    if removed:
        parts.append("nicht mehr in der Liste: " + ", ".join(removed))
    if denied:
        parts.append("nicht geändert (fehlende Berechtigung): " + ", ".join(denied))
    if without_account:
        parts.append(f"ohne iudb-Zugang ({len(without_account)}): " + ", ".join(without_account))
    if changed or removed:
        AuditEvent.log(
            None,
            "member.ranks",
            f"Ränge aus der Mitgliederliste übernommen ({len(changed) + len(removed)})",
            data={"changes": "; ".join(changed + removed)},
            user=submitter,
        )
    status = "updated" if changed or removed else "unchanged"
    return Outcome(status, ". ".join(parts) or "Alle Ränge sind aktuell.", url)


@handles("genetics")
def save_genetics(record, paste):
    """The submitter's colonizable gravity range from the "Genetik" tab."""
    url = reverse("profile")
    user = paste.submitted_by
    low, high = record.data.get("gravity_min"), record.data.get("gravity_max")
    if user is None or low is None or high is None:
        return Outcome("skipped", "Gravitationsbereich nicht zuzuordnen.", url)
    if user.gravity_updated_at and user.gravity_updated_at > paste.submitted_at:
        return Outcome("unchanged", "Neuere Angabe zur Gravitation im Profil vorhanden.", url)
    changed = (user.gravity_min, user.gravity_max) != (low, high)
    user.gravity_min, user.gravity_max, user.gravity_updated_at = low, high, paste.submitted_at
    user.save(update_fields=["gravity_min", "gravity_max", "gravity_updated_at"])
    label = record.label.removeprefix("Genetik: ")
    return Outcome("updated" if changed else "unchanged", f"{label} ins Profil übernommen", url)
