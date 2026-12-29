"""Registry of retention tasks run by ``manage.py cleanup``.

Each app registers its own tasks in ``<app>/cleanup.py`` with ``@cleanup_task``; the command
discovers these modules, so ``core`` knows no domain models. A task gets the current time and a
dry-run flag and returns the number of rows it deleted (or would delete); a task that does
something else names it with ``done`` and ``planned``. Tasks must be safe to
run repeatedly (the command runs daily).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime


@dataclass
class CleanupTask:
    key: str
    label: str  # German, shown in the command output
    func: Callable[[datetime, bool], int]
    done: str = "gelöscht"  # German, follows the number in the command output
    planned: str = "würde löschen"  # the same for a dry run


_TASKS: dict[str, CleanupTask] = {}


def cleanup_task(key: str, label: str, **words: str):
    def decorator(func):
        _TASKS[key] = CleanupTask(key, label, func, **words)
        return func

    return decorator


def all_tasks() -> list[CleanupTask]:
    from django.utils.module_loading import autodiscover_modules

    autodiscover_modules("cleanup")
    return sorted(_TASKS.values(), key=lambda task: task.key)


def delete_in_chunks(queryset, dry_run: bool) -> int:
    """Delete the rows of ``queryset`` in chunks of primary keys (keeps SQLite parameter lists short)."""
    return delete_pks(queryset.model, list(queryset.values_list("pk", flat=True)), dry_run)


def delete_pks(model, pks: list, dry_run: bool, chunk: int = 500) -> int:
    if not dry_run:
        for start in range(0, len(pks), chunk):
            model.objects.filter(pk__in=pks[start : start + chunk]).delete()
    return len(pks)
