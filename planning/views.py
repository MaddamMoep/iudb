from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Max
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.permissions import submit_required
from logistics.models import Order
from techtree.models import MemberPlanet, TechItem
from techtree.views import group_items, queue_state

from .evaluate import evaluate
from .forms import GoalForm, NewGoalForm, PlanForm
from .models import BuildPlan, PlanGoal
from .orders import order_url

MAX_PLANS = 20
MAX_GOALS = 60


def _own_plan(request, pk) -> BuildPlan:
    """Only the owner changes a plan; HC and up may look at it."""
    plan = get_object_or_404(BuildPlan, pk=pk)
    if plan.user_id != request.user.pk:
        raise PermissionDenied("Nur das Mitglied selbst kann seinen Ausbauplan ändern.")
    return plan


def _own_goal(request, pk) -> PlanGoal:
    goal = get_object_or_404(PlanGoal.objects.select_related("plan", "item"), pk=pk)
    _own_plan(request, goal.plan_id)
    return goal


def _to_goals(plan: BuildPlan):
    return redirect(plan.get_absolute_url() + "#ziele")


def _planets(user):
    return MemberPlanet.objects.filter(user=user).prefetch_related("constructions")


@submit_required
def plan_list(request):
    """The member's own plans; admins, HP and HC also see those of the others. ``?ziel=<slug>``
    (from the path planner or a team goal, there with ``anzahl``) offers to put it on one of the plans."""
    target = TechItem.objects.filter(slug=request.GET.get("ziel", ""), is_placeholder=False).first()
    query = ""
    if target:
        amount = {"anzahl": request.GET["anzahl"]} if request.GET.get("anzahl", "").isdecimal() else {}
        query = f"?{urlencode({'ziel': target.slug} | amount)}"
    plans = BuildPlan.objects.annotate(goal_count=Count("goals"))
    own = list(plans.filter(user=request.user))
    form = PlanForm(request.POST or None)
    if request.method == "POST":
        if len(own) >= MAX_PLANS:
            messages.error(request, f"Mehr als {MAX_PLANS} Pläne gehen nicht. Lösche zuerst einen alten.")
        elif form.is_valid():
            plan = form.save(commit=False)
            plan.user = request.user
            plan.save()
            return redirect(plan.get_absolute_url() + query)
    others = []
    if request.user.can_manage_members:
        others = plans.filter(user__is_active=True).exclude(user=request.user).select_related("user")
    context = {"form": form, "own": own, "others": others, "target": target, "query": query}
    return render(request, "planning/plan_list.html", context)


@submit_required
def plan_detail(request, pk):
    plan = get_object_or_404(BuildPlan.objects.select_related("user"), pk=pk)
    if not plan.visible_to(request.user):
        raise PermissionDenied("Diesen Ausbauplan sehen nur das Mitglied selbst, HC, HP und Admins.")
    now = timezone.now()
    may_change = plan.user_id == request.user.pk
    result = evaluate(plan, now)
    planets = [] if plan.from_scratch else list(_planets(plan.user))
    context = {
        "plan": plan,
        "result": result,
        "finish": result.research_finish(now),
        "may_change": may_change,
        "planets": planets,
        "queues": [queue_state(planet, now) for planet in planets if planet.queue_seen_at],
    }
    if may_change:
        items = TechItem.objects.filter(is_placeholder=False).order_by("kind", "category", "name")
        context["target_groups"] = group_items(items, set())
        context["selected"] = request.GET.get("ziel", "")
        amount = request.GET.get("anzahl", "")
        context["amount"] = amount if amount.isdecimal() else 1
        context["order_url"] = order_url(result, plan.name)
        context["open_orders"] = Order.objects.filter(requester=request.user, status=Order.Status.OPEN).count()
    return render(request, "planning/plan_detail.html", context)


@submit_required
def plan_edit(request, pk):
    plan = _own_plan(request, pk)
    form = PlanForm(request.POST or None, instance=plan)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Gespeichert.")
        return redirect(plan)
    return render(request, "planning/form.html", {"form": form, "plan": plan, "title": "Plan bearbeiten"})


@require_POST
@submit_required
def plan_delete(request, pk):
    plan = _own_plan(request, pk)
    plan.delete()
    messages.success(request, f"Plan „{plan.name}“ gelöscht.")
    return redirect("plan_list")


@require_POST
@submit_required
def goal_add(request, pk):
    plan = _own_plan(request, pk)
    form = NewGoalForm(request.POST)
    if plan.goals.count() >= MAX_GOALS:
        messages.error(request, f"Mehr als {MAX_GOALS} Ziele pro Plan gehen nicht.")
    elif form.is_valid():
        goal = form.save(commit=False)
        goal.plan = plan
        goal.order = (plan.goals.aggregate(last=Max("order"))["last"] or 0) + 1
        goal.save()
        plan.save(update_fields=["updated_at"])
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
    return _to_goals(plan)


@submit_required
def goal_edit(request, pk):
    goal = _own_goal(request, pk)
    form = GoalForm(request.POST or None, instance=goal)
    if request.method == "POST" and form.is_valid():
        form.save()
        goal.plan.save(update_fields=["updated_at"])
        return _to_goals(goal.plan)
    context = {"form": form, "plan": goal.plan, "title": goal.item.name, "planets": _planets(request.user)}
    return render(request, "planning/form.html", context)


@require_POST
@submit_required
def goal_move(request, pk):
    """Swap a goal with the one before ("hoch") or after it."""
    goal = _own_goal(request, pk)
    with transaction.atomic():
        goals = list(goal.plan.goals.all())
        index = goals.index(goal)
        other = index - 1 if request.POST.get("richtung") == "hoch" else index + 1
        if 0 <= other < len(goals):
            goals[index], goals[other] = goals[other], goals[index]
            for order, entry in enumerate(goals, start=1):
                entry.order = order
            PlanGoal.objects.bulk_update(goals, ["order"])
            goal.plan.save(update_fields=["updated_at"])
    return _to_goals(goal.plan)


@require_POST
@submit_required
def goal_done(request, pk):
    """Tick a goal off by hand, or take the tick back."""
    goal = _own_goal(request, pk)
    goal.done_at = None if goal.done_at else timezone.now()
    goal.save(update_fields=["done_at"])
    goal.plan.save(update_fields=["updated_at"])
    return _to_goals(goal.plan)


@require_POST
@submit_required
def goal_delete(request, pk):
    goal = _own_goal(request, pk)
    goal.delete()
    goal.plan.save(update_fields=["updated_at"])
    return _to_goals(goal.plan)
