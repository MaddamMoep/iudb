from django.conf import settings
from django.db import models
from django.urls import reverse


class BuildPlan(models.Model):
    """A member's ordered list of goals. Only the goals are stored; the steps, costs and progress
    are computed from the tech tree and the member's newest data (``planning.evaluate``)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="build_plans", verbose_name="Mitglied"
    )
    name = models.CharField("Name", max_length=100)
    from_scratch = models.BooleanField(
        "Neustart",
        default=False,
        help_text="Plant ab null: Vorhandenes, Vorräte und Staatsform zählen nicht.",
    )
    created_at = models.DateTimeField("Erstellt", auto_now_add=True)
    updated_at = models.DateTimeField("Geändert", auto_now=True)

    class Meta:
        verbose_name = "Ausbauplan"
        verbose_name_plural = "Ausbaupläne"
        ordering = ["user__username", "name", "pk"]

    def __str__(self):
        return f"{self.user}: {self.name}"

    def get_absolute_url(self):
        return reverse("plan_detail", args=[self.pk])

    def visible_to(self, user) -> bool:
        """The owner, and admins, HP and HC."""
        return self.user_id == user.pk or user.can_manage_members


class PlanGoal(models.Model):
    """ "3 × kleine Eisenmine auf 3:42:3". ``amount`` is the wanted total, not what is added.

    A building with levels has one entry per level in the game, so there it is the wanted level."""

    plan = models.ForeignKey(BuildPlan, on_delete=models.CASCADE, related_name="goals")
    order = models.PositiveIntegerField("Reihenfolge", default=0)
    item = models.ForeignKey("techtree.TechItem", on_delete=models.CASCADE, related_name="+", verbose_name="Ziel")
    amount = models.PositiveIntegerField("Anzahl oder Stufe", default=1)
    planet = models.CharField(
        "Planet", max_length=100, blank=True, help_text="Koordinaten oder ein eigener Name; leer: egal wo."
    )
    done_at = models.DateTimeField("Von Hand abgehakt", null=True, blank=True)

    class Meta:
        verbose_name = "Ziel"
        verbose_name_plural = "Ziele"
        ordering = ["order", "pk"]

    def __str__(self):
        return f"{self.amount} × {self.item}"


class TeamGoalQuerySet(models.QuerySet):
    def open(self):
        return self.filter(closed_at__isnull=True)


class TeamGoal(models.Model):
    """A goal of the alliance: every member, or a number of them, should have ``amount`` × ``item``."""

    item = models.ForeignKey("techtree.TechItem", on_delete=models.CASCADE, related_name="+", verbose_name="Ziel")
    amount = models.PositiveIntegerField("Anzahl oder Stufe", default=1)
    wanted = models.PositiveSmallIntegerField(
        "Wie viele Mitglieder", null=True, blank=True, help_text="Leer: alle Mitglieder."
    )
    due = models.DateField("Bis", null=True, blank=True)
    note = models.CharField("Notiz", max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField("Erstellt", auto_now_add=True)
    closed_at = models.DateTimeField("Abgeschlossen", null=True, blank=True)

    objects = TeamGoalQuerySet.as_manager()

    class Meta:
        verbose_name = "Teamziel"
        verbose_name_plural = "Teamziele"
        ordering = [models.F("due").asc(nulls_last=True), "pk"]

    def __str__(self):
        return f"{self.amount} × {self.item}"


class TeamAssignment(models.Model):
    """A member who takes on a team goal. For a goal of all members it only carries the tick."""

    goal = models.ForeignKey(TeamGoal, on_delete=models.CASCADE, related_name="assignments")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="team_assignments")
    done_at = models.DateTimeField("Von Hand abgehakt", null=True, blank=True)

    class Meta:
        verbose_name = "Zuteilung"
        verbose_name_plural = "Zuteilungen"
        ordering = ["user__username"]
        constraints = [models.UniqueConstraint(fields=["goal", "user"], name="teamassignment_unique")]

    def __str__(self):
        return f"{self.user}: {self.goal}"
