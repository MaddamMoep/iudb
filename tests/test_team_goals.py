"""Team goals: progress, who takes them on, what is missing, and orders for it."""

from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditEvent
from economy.models import PlanetStatus
from ingest.models import Paste
from logistics.models import Order
from planning.models import BuildPlan, PlanGoal, TeamAssignment, TeamGoal
from planning.orders import order_url
from planning.team import load, open_goals_of, team_need
from techtree.models import OwnedTech

from .test_build_plan import make_item, make_planet, result_of

pytestmark = pytest.mark.django_db

PAGE = "/ausbauplan/team/"


@pytest.fixture
def mine():
    return make_item("Mine", costs={"Eisen": 100, "Credits": 5}, duration="3 Std.")


@pytest.fixture
def yard(mine):
    return make_item("Werft", requires=[mine], costs={"Eisen": 1000})


@pytest.fixture
def leader(make_user):
    user = make_user("hc")
    user.game_rank = user.GameRank.HC
    user.save()
    return user


def states():
    return load(list(TeamGoal.objects.open()), timezone.now())[2]


def add_stock(user, iron, position=3):
    PlanetStatus.objects.create(
        user=user,
        galaxy=3,
        system=42,
        position=position,
        resources={"eisen": {"name": "Eisen", "amount": iron, "per_hour": 5}},
        seen_at=timezone.now(),
        is_latest=True,
        paste=Paste.objects.create(submitted_by=user, raw_text=f"{user} {position}"),
    )


def test_progress_of_all_members(member, make_user, guest, mine):
    other = make_user("anderer")
    inactive = make_user("weg")
    inactive.is_active = False
    inactive.save()
    make_planet(member, {mine: 5})
    make_planet(other, {mine: 2}, coords=(3, 42, 5))
    TeamGoal.objects.create(item=mine, amount=5)
    state = states()[0]
    assert [(m.user.username, m.state.have, m.done) for m in state.members] == [
        ("anderer", 2, False),
        ("mitglied", 5, True),
    ]
    assert (state.done_count, state.wanted, state.percent, state.reached) == (1, 2, 50, False)


def test_goal_for_a_number_of_members(member, make_user, yard):
    make_user("a"), make_user("b")
    goal = TeamGoal.objects.create(item=yard, wanted=2, due=timezone.localdate() - timedelta(days=1))
    OwnedTech.objects.create(user=member, item=yard)
    state = states()[0]
    assert (state.open_places, state.reached, state.overdue) == (1, False, True)
    TeamAssignment.objects.create(goal=goal, user=state.members[0].user)
    assert states()[0].open_places == 0
    TeamAssignment.objects.update(done_at=timezone.now())
    state = states()[0]
    assert state.reached and not state.overdue


def test_start_page_names_only_the_members_own_goals(member_client, member, mine, yard):
    TeamGoal.objects.create(item=mine)
    TeamGoal.objects.create(item=yard, wanted=1)
    assert [s.goal.item for s in open_goals_of(member, timezone.now())] == [mine]
    assert "Teamziele, die für dich offen sind: Mine." in member_client.get(reverse("home")).content.decode()
    OwnedTech.objects.create(user=member, item=mine)
    assert "Teamziele, die für dich" not in member_client.get(reverse("home")).content.decode()


def test_need_of_all_members(member, make_user, mine, yard):
    other = make_user("anderer")
    third = make_user("dritter")
    OwnedTech.objects.create(user=third, item=yard)
    add_stock(member, 300)
    TeamGoal.objects.create(item=yard)
    goals = list(TeamGoal.objects.open())
    members, have, current = load(goals, timezone.now())
    need = team_need(current, members, have)
    assert [user for user, _, _ in need.rows] == [other, member]
    iron = [key for key, _ in need.names].index("eisen")
    assert need.needed[iron] == 2200
    assert need.missing[iron] == 800  # the stock of the other member is not known
    assert need.without_stock == [other]


def test_leader_sets_edits_and_closes_a_goal(client, leader, mine):
    client.force_login(leader)
    data = {"item": "mine", "amount": 3, "wanted": "", "due": "2027-01-15", "note": "für alle"}
    client.post(reverse("team_goal_create"), data)
    goal = TeamGoal.objects.get()
    assert (goal.amount, goal.wanted, goal.created_by) == (3, None, leader)
    client.post(reverse("team_goal_edit", args=[goal.pk]), {"amount": 4, "wanted": 2, "due": "", "note": ""})
    goal.refresh_from_db()
    assert (goal.amount, goal.wanted, goal.due) == (4, 2, None)
    page = client.post(reverse("team_goal_create"), data | {"wanted": 0})
    assert "mindestens 1 Mitglied" in page.content.decode() and TeamGoal.objects.count() == 1
    client.post(reverse("team_goal_close", args=[goal.pk]))
    assert "Abgeschlossen" in client.get(PAGE).content.decode()
    assert not TeamGoal.objects.open().exists()
    client.post(reverse("team_goal_assign", args=[goal.pk]))
    assert not TeamAssignment.objects.exists()
    assert AuditEvent.objects.filter(action__startswith="teamgoal.").count() == 3


def test_taking_on_and_assigning(client, member, leader, make_user, mine):
    other = make_user("anderer")
    goal = TeamGoal.objects.create(item=mine, wanted=2)
    assign, done = reverse("team_goal_assign", args=[goal.pk]), reverse("team_goal_done", args=[goal.pk])
    client.force_login(member)
    client.post(done)
    assert not TeamAssignment.objects.exists()  # not taken on yet
    client.post(assign)
    assert client.post(assign, {"mitglied": other.pk}).status_code == 403
    client.post(done)
    assert TeamAssignment.objects.get().done_at
    client.post(done)
    assert TeamAssignment.objects.get().done_at is None
    client.post(assign, {"weg": 1})
    assert not TeamAssignment.objects.exists()
    client.force_login(leader)
    client.post(assign, {"mitglied": other.pk})
    assert TeamAssignment.objects.get().user == other
    assert "Übernommen von: anderer" in client.get(PAGE).content.decode()


def test_rights(client, member, guest, leader, mine):
    goal = TeamGoal.objects.create(item=mine)
    client.force_login(member)
    assert client.get(PAGE).status_code == 200
    for name, args in (("team_goal_create", []), ("team_goal_edit", [goal.pk]), ("team_need", [])):
        assert client.get(reverse(name, args=args)).status_code == 403
    assert client.post(reverse("team_goal_close", args=[goal.pk])).status_code == 403
    client.force_login(guest)
    assert client.get(PAGE).status_code == 403
    client.force_login(leader)
    assert client.get(reverse("team_need")).status_code == 200


def test_the_page_needs_no_more_queries_for_more_members(
    client, member, make_user, mine, django_assert_max_num_queries
):
    TeamGoal.objects.create(item=mine, wanted=3)
    for number in range(12):
        make_planet(make_user(f"m{number}"), {mine: 1}, coords=(3, 42, number + 1), game_id=number)
    client.force_login(member)
    with django_assert_max_num_queries(25):
        client.get(PAGE)


def test_pages_without_goals(admin_client):
    assert "Noch keine offenen Teamziele" in admin_client.get(PAGE).content.decode()
    assert "Niemand" in admin_client.get(reverse("team_need")).content.decode()


def test_order_for_what_is_missing(member_client, member, mine):
    add_stock(member, 30)
    plan = BuildPlan.objects.create(user=member, name="Minen & mehr")
    PlanGoal.objects.create(plan=plan, item=mine, amount=2, planet="3:42:5")
    url = order_url(result_of(plan), plan.name)
    # credits cannot be sent
    assert parse_qs(urlsplit(url).query) == {"eisen": ["170"], "zweck": ["Minen & mehr"], "ziel": ["3:42:5"]}
    assert "Fehlendes bestellen" in member_client.get(plan.get_absolute_url()).content.decode()
    form = member_client.get(url).context["form"]
    assert form.initial["target"] == "3:42:5" and form.initial["purpose"] == "Minen & mehr"
    assert 170 in form.initial.values()
    assert not Order.objects.exists()
    odd = member_client.get(reverse("order_create"), {"eisen": "-5", "stahl": "viel", "ziel": "nirgends"})
    assert not [key for key in odd.context["form"].initial if key.startswith("res_")]


def test_team_goal_goes_into_a_plan_with_its_amount(member_client, member, mine):
    plan = BuildPlan.objects.create(user=member, name="x")
    query = "?ziel=mine&anzahl=7"
    assert (
        f"{plan.get_absolute_url()}?ziel=mine&amp;anzahl=7"
        in member_client.get(reverse("plan_list") + query).content.decode()
    )
    assert 'value="7" required' in member_client.get(plan.get_absolute_url() + query).content.decode()
