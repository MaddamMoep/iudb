"""Team goals: who has what, who takes on what, and what the members still need for it."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime

from django.contrib.auth import get_user_model
from django.utils import timezone

from .evaluate import Evaluation, GoalState, evaluate_goals, progress
from .holdings import Holdings, holdings_of
from .models import PlanGoal, TeamAssignment, TeamGoal
from .requirements import TechRules


@dataclass
class MemberProgress:
    user: object
    state: GoalState
    assignment: TeamAssignment | None

    @property
    def done(self) -> bool:
        return self.state.done

    @property
    def percent(self) -> int:
        return min(round(100 * self.state.have / self.state.goal.amount), 100)


@dataclass
class TeamGoalState:
    goal: TeamGoal
    today: date
    members: list[MemberProgress] = field(default_factory=list)

    @property
    def wanted(self) -> int:
        return len(self.members) if self.goal.wanted is None else self.goal.wanted

    @property
    def done_count(self) -> int:
        return sum(member.done for member in self.members)

    @property
    def reached(self) -> bool:
        return self.wanted > 0 and self.done_count >= self.wanted

    @property
    def percent(self) -> int:
        return min(round(100 * self.done_count / self.wanted), 100) if self.wanted else 0

    @property
    def assigned(self) -> list[MemberProgress]:
        return [member for member in self.members if member.assignment is not None]

    @property
    def open_places(self) -> int:
        """How many members are still to be found, for a goal of a number of members."""
        if self.goal.wanted is None:
            return 0
        return max(self.goal.wanted - sum(m.done or m.assignment is not None for m in self.members), 0)

    @property
    def overdue(self) -> bool:
        return self.goal.due is not None and self.goal.due < self.today and not self.reached

    def of(self, user) -> MemberProgress | None:
        return next((member for member in self.members if member.user.pk == user.pk), None)


def team_members() -> list:
    """Active members and admins, not guests."""
    User = get_user_model()
    return list(User.objects.filter(is_active=True, role__in=(User.Role.ADMIN, User.Role.MEMBER)).order_by("username"))


def as_goal(goal: TeamGoal, assignment: TeamAssignment | None) -> PlanGoal:
    """The team goal as a goal of one member (not stored), for the same evaluation as in a plan."""
    done_at = assignment.done_at if assignment else None
    return PlanGoal(item=goal.item, amount=goal.amount, done_at=done_at)


def team_states(goals: list[TeamGoal], members: list, have: dict[int, Holdings]) -> list[TeamGoalState]:
    today = timezone.localdate()
    assignments = {(a.goal_id, a.user_id): a for a in TeamAssignment.objects.filter(goal__in=goals)}
    states = []
    for goal in goals:
        state = TeamGoalState(goal, today)
        for user in members:
            assignment = assignments.get((goal.pk, user.pk))
            state.members.append(MemberProgress(user, progress(have[user.pk], as_goal(goal, assignment)), assignment))
        states.append(state)
    return states


def due_for(states: list[TeamGoalState], user) -> list[TeamGoalState]:
    """The goals the member still has to do: those of all members and those they took on."""
    result = []
    for state in states:
        mine = state.of(user)
        if mine is not None and not mine.done and (state.goal.wanted is None or mine.assignment is not None):
            result.append(state)
    return result


def need_of(user, states: list[TeamGoalState], have: Holdings, rules: TechRules | None = None) -> Evaluation | None:
    """Steps, costs and shortages of the member's open team goals; None if there are none."""
    goals = [state.of(user).state.goal for state in due_for(states, user)]
    return evaluate_goals(user, goals, have, rules) if goals else None


@dataclass
class TeamNeed:
    """What all members together still need for their team goals."""

    names: list[tuple[str, str]] = field(default_factory=list)  # (key, name) of the resources
    rows: list[tuple[object, Evaluation, list]] = field(default_factory=list)  # (member, result, cells)
    needed: list[int] = field(default_factory=list)
    missing: list[int] = field(default_factory=list)
    without_stock: list = field(default_factory=list)  # members whose stock is not known


def team_need(states: list[TeamGoalState], members: list, have: dict[int, Holdings]) -> TeamNeed:
    rules = TechRules()
    result = TeamNeed()
    found = []
    names: dict[str, str] = {}
    needed, missing = Counter(), Counter()
    for user in members:
        need = need_of(user, states, have[user.pk], rules)
        if need is None:
            continue
        found.append((user, need))
        if not need.stock.planets:
            result.without_stock.append(user)
        for row in need.resources:
            names[row.key] = row.name
            needed[row.key] += row.need
            missing[row.key] += row.missing or 0
    result.names = list(names.items())
    for user, need in found:
        cells = {row.key: row for row in need.resources}
        result.rows.append((user, need, [cells.get(key) for key in names]))
    result.needed = [needed[key] for key in names]
    result.missing = [missing[key] for key in names]
    return result


def load(goals: list[TeamGoal], now: datetime) -> tuple[list, dict[int, Holdings], list[TeamGoalState]]:
    members = team_members()
    have = holdings_of(members, now) if goals else {}
    return members, have, team_states(goals, members, have) if goals else []


def open_goals_of(user, now: datetime) -> list[TeamGoalState]:
    """For the start page: the member's own open team goals, without looking at the others."""
    goals = list(TeamGoal.objects.open().select_related("item"))
    if not goals:
        return []
    return due_for(team_states(goals, [user], holdings_of([user], now)), user)
