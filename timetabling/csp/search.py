"""Chronological backtracking search with Minimum Remaining Values (MRV)
and Forward Checking.

At each recursive step the solver:

* selects the unassigned course with the fewest values in its current
  working domain (MRV; ties go to the alphabetically earliest course code);
* tries a value from that working domain;
* forwards-checks every other unassigned course by removing values that
  :func:`~timetabling.csp.constraints.check_candidate` rejects after the new
  assignment;
* fails the branch immediately if any working domain becomes empty;
* restores removed values and undoes the assignment when backtracking.

Working domains start as copies of :func:`~timetabling.csp.domains.build_initial_domains`
and are never read back from the original domains once pruned. There is no
soft-constraint optimisation and no database persistence.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .constraints import check_candidate, check_complete_assignment
from .domains import build_initial_domains
from .representation import AssignmentValue, CourseVariable, SchedulingProblem
from .soft_constraints import SoftScore


@dataclass(frozen=True)
class SearchResult:
    """The outcome of one backtracking or optimisation run.

    ``assignment`` is empty on failure. On success it contains exactly one
    ``(period, hall)`` value for every course variable, and it is a copy, so
    the caller cannot mutate the solver's internal state. The optional
    soft-score fields are populated by ``optimize_timetable`` and retain their
    defaults when ``backtracking_search`` is used.
    """

    success: bool
    assignment: Mapping[int, AssignmentValue]
    message: str
    nodes_visited: int = 0
    backtracks: int = 0
    soft_score: SoftScore | None = None
    solutions_evaluated: int = 0
    optimization_limit_reached: bool = False

    @property
    def assigned_count(self) -> int:
        return len(self.assignment)


@dataclass
class _SearchState:
    """Mutable counters kept outside the recursive function signature."""

    nodes_visited: int = 0
    backtracks: int = 0


def backtracking_search(problem: SchedulingProblem) -> SearchResult:
    """Find one complete assignment that satisfies every hard constraint.

    The search is depth-first and selects the next unassigned course by
    Minimum Remaining Values (alphabetical course code on ties), trying its
    currently legal values in domain order. It returns as soon as a complete
    valid assignment is found; otherwise it exhausts the space and reports
    failure.
    """
    variables = problem.variables
    if not variables:
        return SearchResult(
            success=True,
            assignment={},
            message="No courses need scheduling.",
        )

    initial_domains = build_initial_domains(problem)
    empty_domains = [
        variable.course_code
        for variable in variables
        if not initial_domains[variable.course_id]
    ]
    if empty_domains:
        return SearchResult(
            success=False,
            assignment={},
            message=(
                "No solution: no legal (period, hall) value exists for "
                + ", ".join(empty_domains)
                + "."
            ),
        )

    # Working domains are a mutable copy of the initial domains; Forward
    # Checking replaces entries in this copy without touching the original.
    working_domains: dict[int, tuple[AssignmentValue, ...]] = dict(
        initial_domains
    )
    assignment: dict[int, AssignmentValue] = {}
    state = _SearchState()

    if _search(problem, variables, working_domains, assignment, state):
        # Defensive final check: every assignment was validated incrementally,
        # but a complete check makes the guarantee explicit and catches a
        # future mistake in check_candidate.
        violations = check_complete_assignment(problem, assignment)
        if violations:
            return SearchResult(
                success=False,
                assignment={},
                message=(
                    "No solution: the search produced an assignment that failed "
                    f"the final hard-constraint check ({violations[0].code.value})."
                ),
                nodes_visited=state.nodes_visited,
                backtracks=state.backtracks,
            )
        return SearchResult(
            success=True,
            assignment=dict(assignment),
            message=f"Scheduled all {len(variables)} course(s).",
            nodes_visited=state.nodes_visited,
            backtracks=state.backtracks,
        )

    return SearchResult(
        success=False,
        assignment={},
        message="No solution: every legal value was tried and rejected.",
        nodes_visited=state.nodes_visited,
        backtracks=state.backtracks,
    )


def _search(
    problem: SchedulingProblem,
    variables: tuple[CourseVariable, ...],
    working_domains: dict[int, tuple[AssignmentValue, ...]],
    assignment: dict[int, AssignmentValue],
    state: _SearchState,
) -> bool:
    """Select by MRV, assign, forward-check, and recurse.

    MRV reads the current working domains directly because Forward Checking
    has already removed values inconsistent with the current assignment.
    After trying a value, every remaining unassigned course is pruned with
    :func:`~timetabling.csp.constraints.check_candidate`. Removed values are
    recorded in a trail and restored when the branch fails.
    """
    if len(assignment) == len(variables):
        return True

    state.nodes_visited += 1

    selected: CourseVariable | None = None
    for variable in variables:
        if variable.course_id in assignment:
            continue
        if selected is None or (
            len(working_domains[variable.course_id]),
            variable.course_code,
        ) < (
            len(working_domains[selected.course_id]),
            selected.course_code,
        ):
            selected = variable

    # ``len(assignment) < len(variables)`` guarantees a selection.
    assert selected is not None

    for value in working_domains[selected.course_id]:
        assignment[selected.course_id] = value

        # Forward Checking: prune every remaining unassigned working domain.
        # Each changed course records its old values so this branch can be
        # undone exactly.
        trail: list[tuple[int, tuple[AssignmentValue, ...]]] = []
        branch_is_viable = True
        for variable in variables:
            if variable.course_id in assignment:
                continue

            old_values = working_domains[variable.course_id]
            new_values = tuple(
                candidate
                for candidate in old_values
                if not check_candidate(
                    problem, assignment, variable.course_id, candidate
                )
            )
            if len(new_values) != len(old_values):
                working_domains[variable.course_id] = new_values
                trail.append((variable.course_id, old_values))
            if not new_values:
                branch_is_viable = False
                break

        if branch_is_viable and _search(
            problem, variables, working_domains, assignment, state
        ):
            return True

        # Restore all values removed for this branch, in reverse order, and
        # undo the assignment before trying the next value.
        for course_id, old_values in reversed(trail):
            working_domains[course_id] = old_values
        del assignment[selected.course_id]
        state.backtracks += 1

    return False
