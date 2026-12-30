from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Max, Min
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import submit_required

from . import defense, strike
from .forms import PledgeForm, StrikeForm, WaveForm
from .models import Strike, Wave, WavePledge

MAX_WAVES = 10

# Guests never see an attack plan, even where the site lets them see the economy: ``submit_required``.


def _may_change(user, plan: Strike) -> bool:
    return user.can_submit and (plan.created_by_id == user.pk or user.can_manage_members)


def _refuse(request, plan: Strike) -> bool:
    """Whether the plan cannot be changed, with a message why."""
    if not _may_change(request.user, plan):
        messages.error(request, "Nur den eigenen Plan oder als Admin, HP oder HC.")
    elif plan.closed_at:
        messages.error(request, "Der Plan ist schon beendet.")
    else:
        return False
    return True


def _to_wave(wave: Wave):
    return redirect(f"{reverse('strike_detail', args=[wave.strike_id])}?welle={wave.pk}#welle-{wave.pk}")


@submit_required
def strike_list(request):
    """ "Angriffspläne": attacks of the alliance and drills for them."""
    plans = Strike.objects.select_related("created_by").annotate(
        wave_count=Count("waves", distinct=True),
        pledge_count=Count("waves__pledges", distinct=True),
        first=Min("waves__arrival_at"),
        last=Max("waves__arrival_at"),
    )
    current = plans.open()
    past = plans.exclude(pk__in=Strike.objects.open().values("pk"))[:20]
    return render(request, "fleet/strike_list.html", {"current": current, "past": past})


@submit_required
def strike_create(request):
    """A new plan with its first wave."""
    initial = {"target": request.GET["target"]} if "target" in request.GET else {}
    form = StrikeForm(request.POST or None, initial=initial)
    wave_form = WaveForm(request.POST or None, initial={"name": "Welle 1"})
    if request.method == "POST" and form.is_valid() & wave_form.is_valid():
        with transaction.atomic():
            plan = form.save(commit=False)
            plan.created_by = request.user
            plan.save()
            wave_form.instance.strike = plan
            wave_form.save()
        AuditEvent.log(request, "strike.created", f"{plan.kind} auf {plan.coords} angelegt")
        messages.success(request, f"{plan.kind} angelegt. Alle Mitglieder sehen ihn auf der Startseite, Gäste nicht.")
        return redirect(plan)
    return render(request, "fleet/strike_form.html", {"form": form, "wave_form": wave_form})


@submit_required
def strike_edit(request, pk):
    plan = get_object_or_404(Strike, pk=pk)
    if _refuse(request, plan):
        return redirect(plan)
    form = StrikeForm(request.POST or None, instance=plan)
    if request.method == "POST" and form.is_valid():
        form.save()
        AuditEvent.log(request, "strike.edited", f"{plan.kind} auf {plan.coords} geändert")
        messages.success(request, "Gespeichert. Die Startzeiten der Zusagen sind neu berechnet.")
        return redirect(plan)
    return render(request, "fleet/strike_form.html", {"form": form, "plan": plan})


@submit_required
def strike_detail(request, pk):
    plan = get_object_or_404(Strike.objects.select_related("created_by"), pk=pk)
    now = timezone.now()
    waves = list(plan.waves.all())
    for wave in waves:
        wave.strike = plan
    flights = strike.flights_by_wave(plan, waves)
    rows = []
    for wave in waves:
        states = strike.wave_states(wave, flights[wave.pk])
        rows.append({"wave": wave, "states": states, "totals": defense.totals(states), "flights": flights[wave.pk]})
    open_waves = [wave for wave in waves if wave.is_open]
    chosen = next((w for w in open_waves if str(w.pk) == request.GET.get("welle")), None)
    chosen = chosen or (open_waves[0] if open_waves else None)
    may_change = _may_change(request.user, plan) and plan.closed_at is None
    context = {
        "plan": plan,
        "now": now,
        "near": strike.NEAR,
        "info": strike.target_info(plan),
        "waves": rows,
        "open_waves": open_waves,
        "chosen": chosen,
        "helpers": defense.helpers(chosen, now) if chosen else [],
        "may_change": may_change,
        "wave_form": WaveForm(initial={"name": f"Welle {len(waves) + 1}"}) if may_change else None,
    }
    return render(request, "fleet/strike_detail.html", context)


@require_POST
@submit_required
def strike_close(request, pk):
    plan = get_object_or_404(Strike, pk=pk)
    if not _refuse(request, plan):
        plan.closed_at = timezone.now()
        plan.save(update_fields=["closed_at"])
        AuditEvent.log(request, "strike.closed", f"{plan.kind} auf {plan.coords} beendet")
        messages.success(request, f"{plan.kind} beendet.")
    return redirect(plan)


@require_POST
@submit_required
def wave_add(request, pk):
    plan = get_object_or_404(Strike, pk=pk)
    if _refuse(request, plan):
        return redirect(plan)
    form = WaveForm(request.POST)
    if plan.waves.count() >= MAX_WAVES:
        messages.error(request, f"Mehr als {MAX_WAVES} Wellen gehen nicht.")
    elif form.is_valid():
        form.instance.strike = plan
        return _to_wave(form.save())
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
    return redirect(plan)


def _wave(pk) -> Wave:
    return get_object_or_404(Wave.objects.select_related("strike"), pk=pk)


@submit_required
def wave_edit(request, pk):
    wave = _wave(pk)
    if _refuse(request, wave.strike):
        return redirect(wave.strike)
    form = WaveForm(request.POST or None, instance=wave)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Gespeichert. Die Startzeiten der Zusagen sind neu berechnet.")
        return _to_wave(wave)
    return render(request, "fleet/strike_form.html", {"wave_form": form, "plan": wave.strike, "wave": wave})


@require_POST
@submit_required
def wave_delete(request, pk):
    wave = _wave(pk)
    if not _refuse(request, wave.strike):
        wave.delete()
        messages.success(request, f"{wave.name} gelöscht.")
    return redirect(wave.strike)


@require_POST
@submit_required
def wave_pledge_save(request, pk):
    """Promise own ships from one planet for a wave; 0 takes the promise back."""
    wave = _wave(pk)
    form = PledgeForm(request.POST)
    if not wave.is_open:
        messages.error(request, "Diese Welle ist nicht mehr offen.")
    elif not form.is_valid():
        messages.error(request, "Bitte eine Anzahl ab 0 angeben.")
    else:
        data = form.cleaned_data
        error = strike.pledge(wave, request.user, data["origin"], data["ship"], data["count"], timezone.now())
        if error:
            messages.error(request, error)
        elif data["count"]:
            messages.success(
                request, f"Zugesagt für {wave.name}: {data['count']} × {data['ship']} von {data['origin']}."
            )
        else:
            messages.success(request, "Zusage zurückgenommen.")
    return _to_wave(wave)


@require_POST
@submit_required
def wave_pledge_delete(request, pk):
    pledge = get_object_or_404(WavePledge.objects.select_related("wave__strike"), pk=pk)
    if pledge.user_id != request.user.pk and not request.user.can_manage_members:
        messages.error(request, "Nur die eigene Zusage oder als Admin, HP oder HC.")
    elif not pledge.wave.is_open:
        messages.error(request, "Diese Welle ist nicht mehr offen.")
    else:
        pledge.delete()
        messages.success(request, "Zusage zurückgenommen.")
    return _to_wave(pledge.wave)
