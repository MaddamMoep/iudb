from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import manager_required, submit_required
from logistics.models import Order
from techtree.models import TechItem
from techtree.views import group_items

from .forms import NewTeamGoalForm, TeamGoalForm
from .models import TeamAssignment, TeamGoal
from .orders import order_url
from .team import load, need_of, team_members, team_need

MAX_TEAM_GOALS = 30


def _open_goals() -> list[TeamGoal]:
    return list(TeamGoal.objects.open().select_related("item", "created_by"))


def _target_groups() -> list[dict]:
    return group_items(TechItem.objects.filter(is_placeholder=False).order_by("kind", "category", "name"), set())


def _to_goal(goal: TeamGoal):
    return redirect(f"{reverse('team_goals')}#ziel-{goal.pk}")


@submit_required
def team_goals(request):
    """The open team goals with everyone's progress, and what the member needs for their own."""
    now = timezone.now()
    members, have, states = load(_open_goals(), now)
    need = need_of(request.user, states, have[request.user.pk]) if states else None
    context = {
        "states": states,
        "mine": [(state, state.of(request.user)) for state in states],
        "matrix": [(user, [state.members[index] for state in states]) for index, user in enumerate(members)],
        "result": need,
        "order_url": order_url(need, "Teamziele") if need else "",
        "open_orders": Order.objects.filter(requester=request.user, status=Order.Status.OPEN).count(),
        "closed": TeamGoal.objects.filter(closed_at__isnull=False).select_related("item").order_by("-closed_at")[:10],
    }
    return render(request, "planning/team.html", context)


@manager_required
def team_goal_create(request):
    form = NewTeamGoalForm(request.POST or None)
    if request.method == "POST":
        if TeamGoal.objects.open().count() >= MAX_TEAM_GOALS:
            messages.error(request, f"Mehr als {MAX_TEAM_GOALS} offene Teamziele gehen nicht.")
        elif form.is_valid():
            goal = form.save(commit=False)
            goal.created_by = request.user
            goal.save()
            AuditEvent.log(request, "teamgoal.created", f"Teamziel „{goal}“ angelegt")
            messages.success(request, "Teamziel angelegt. Betroffene Mitglieder sehen es auf der Startseite.")
            return _to_goal(goal)
    context = {"form": form, "title": "Neues Teamziel", "target_groups": _target_groups()}
    context["selected"] = request.POST.get("item") or request.GET.get("ziel", "")
    return render(request, "planning/team_form.html", context)


def _open_goal(request, pk) -> TeamGoal | None:
    goal = get_object_or_404(TeamGoal.objects.select_related("item"), pk=pk)
    if goal.closed_at:
        messages.error(request, "Dieses Teamziel ist schon abgeschlossen.")
        return None
    return goal


@manager_required
def team_goal_edit(request, pk):
    goal = _open_goal(request, pk)
    if goal is None:
        return redirect("team_goals")
    form = TeamGoalForm(request.POST or None, instance=goal)
    if request.method == "POST" and form.is_valid():
        form.save()
        AuditEvent.log(request, "teamgoal.edited", f"Teamziel „{goal}“ geändert")
        return _to_goal(goal)
    return render(request, "planning/team_form.html", {"form": form, "title": goal.item.name, "goal": goal})


@require_POST
@manager_required
def team_goal_close(request, pk):
    goal = _open_goal(request, pk)
    if goal is not None:
        goal.closed_at = timezone.now()
        goal.save(update_fields=["closed_at"])
        AuditEvent.log(request, "teamgoal.closed", f"Teamziel „{goal}“ abgeschlossen")
        messages.success(request, "Teamziel abgeschlossen.")
    return redirect("team_goals")


@require_POST
@submit_required
def team_goal_assign(request, pk):
    """Take on a goal, or give it back (``weg``). For others only admins, HP and HC (``mitglied``)."""
    goal = _open_goal(request, pk)
    if goal is None:
        return redirect("team_goals")
    chosen = request.POST.get("mitglied") or str(request.user.pk)
    user = next((member for member in team_members() if str(member.pk) == chosen), None)
    if user is None:
        messages.error(request, "Bitte ein aktives Mitglied wählen.")
        return _to_goal(goal)
    if user != request.user and not request.user.can_manage_members:
        raise PermissionDenied("Andere einteilen können nur Admins, HP und HC.")
    if goal.wanted is None:
        messages.info(request, "Dieses Ziel gilt schon für alle Mitglieder.")
        return _to_goal(goal)
    if request.POST.get("weg"):
        TeamAssignment.objects.filter(goal=goal, user=user).delete()
        verb = "entfernt"
    else:
        TeamAssignment.objects.get_or_create(goal=goal, user=user)
        verb = "eingeteilt"
    if user != request.user:
        AuditEvent.log(request, "teamgoal.assigned", f"{user} für Teamziel „{goal}“ {verb}")
    return _to_goal(goal)


@require_POST
@submit_required
def team_goal_done(request, pk):
    """The member ticks a goal off for themselves, or takes the tick back."""
    goal = _open_goal(request, pk)
    if goal is None:
        return redirect("team_goals")
    assignment = TeamAssignment.objects.filter(goal=goal, user=request.user).first()
    if assignment is None and goal.wanted is not None:
        messages.error(request, "Übernimm das Ziel zuerst.")
        return _to_goal(goal)
    assignment = assignment or TeamAssignment(goal=goal, user=request.user)
    assignment.done_at = None if assignment.done_at else timezone.now()
    assignment.save()
    return _to_goal(goal)


@manager_required
def team_need_view(request):
    """What every member and all together still need for the team goals."""
    members, have, states = load(_open_goals(), timezone.now())
    return render(request, "planning/team_need.html", {"need": team_need(states, members, have) if states else None})
