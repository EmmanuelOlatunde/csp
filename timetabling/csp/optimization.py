"""Bounded best-so-far soft-constraint optimisation.

The optimiser keeps the existing :func:`~timetabling.csp.search.backtracking_search`
unchanged. It performs its own depth-first traversal using the same MRV
selection, alphabetical tie-breaking, domain order, Forward Checking and hard
constraint checks, but continues after the first solution to look for a lower
``SoftScore.total``. Extra work after the first solution is capped by a
deterministic recursion budget.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .constraints import check_candidate, check_complete_assignment
from .domains import build_initial_domains
from .representation import AssignmentValue, CourseVariable, SchedulingProblem
from .search import SearchResult
from .soft_constraints import SoftScore, evaluate_soft_constraints


@dataclass
class _OptimizationState:
    max_extra_nodes: int
    nodes_visited: int = 0
    backtracks: int = 0
    solutions_evaluated: int = 0
    extra_nodes_used: int = 0
    found_solution: bool = False
    limit_reached: bool = False
    best_assignment: dict[int, AssignmentValue] | None = None
    best_score: SoftScore | None = None


def _consume_extra_node_if_allowed(state: _OptimizationState) -> bool:
    """Allow a recursive call, charging it after the first solution exists."""
    if not state.found_solution:
        return True
    if state.extra_nodes_used >= state.max_extra_nodes:
        state.limit_reached = True
        return False
    state.extra_nodes_used += 1
    return True


def _consider_solution(
    problem: SchedulingProblem,
    assignment: Mapping[int, AssignmentValue],
    state: _OptimizationState,
) -> None:
    """Validate and score one complete leaf, retaining only a strict improvement."""
    if check_complete_assignment(problem, assignment):
        return

    score = evaluate_soft_constraints(problem, assignment)
    state.solutions_evaluated += 1
    state.found_solution = True
    if state.best_score is None or score.total < state.best_score.total:
        state.best_assignment = dict(assignment)
        state.best_score = score


def optimize_timetable(
    problem: SchedulingProblem,
    *,
    max_extra_nodes: int = 10_000,
) -> SearchResult:
    """Find a hard-valid timetable and try to lower its soft penalty.

    The first complete hard-valid assignment is found using the same
    backtracking, MRV, alphabetical tie-breaking, domain ordering and Forward
    Checking rules as :func:`backtracking_search`. After that first solution,
    each additional recursive search call consumes one unit of the
    ``max_extra_nodes`` budget. A zero budget returns the first solution
    without exploring alternatives.

    The best assignment is stored as a copy and retained unless a later
    complete assignment is hard-valid and has a strictly lower
    ``SoftScore.total``. Equal scores keep the earlier solution.
    """
    if max_extra_nodes < 0:
        raise ValueError("max_extra_nodes must be non-negative.")

    variables = problem.variables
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

    working_domains: dict[int, tuple[AssignmentValue, ...]] = dict(
        initial_domains
    )
    assignment: dict[int, AssignmentValue] = {}
    state = _OptimizationState(max_extra_nodes=max_extra_nodes)

    _search_for_best(problem, variables, working_domains, assignment, state)

    if state.best_assignment is None or state.best_score is None:
        return SearchResult(
            success=False,
            assignment={},
            message="No solution: every legal value was tried and rejected.",
            nodes_visited=state.nodes_visited,
            backtracks=state.backtracks,
            solutions_evaluated=state.solutions_evaluated,
            optimization_limit_reached=state.limit_reached,
        )

    # Defensive final check: only validated complete leaves can become ``best``,
    # but verify the stored copy again before returning it to the caller.
    violations = check_complete_assignment(problem, state.best_assignment)
    if violations:
        return SearchResult(
            success=False,
            assignment={},
            message=(
                "No solution: the optimiser's best assignment failed the final "
                f"hard-constraint check ({violations[0].code.value})."
            ),
            nodes_visited=state.nodes_visited,
            backtracks=state.backtracks,
            solutions_evaluated=state.solutions_evaluated,
            optimization_limit_reached=state.limit_reached,
        )

    if not variables:
        message = (
            "No courses need scheduling. "
            f"Soft penalty {state.best_score.total:g}."
        )
    else:
        message = (
            f"Scheduled all {len(variables)} course(s) with soft penalty "
            f"{state.best_score.total:g}."
        )

    return SearchResult(
        success=True,
        assignment=dict(state.best_assignment),
        message=message,
        nodes_visited=state.nodes_visited,
        backtracks=state.backtracks,
        soft_score=state.best_score,
        solutions_evaluated=state.solutions_evaluated,
        optimization_limit_reached=state.limit_reached,
    )


def _search_for_best(
    problem: SchedulingProblem,
    variables: tuple[CourseVariable, ...],
    working_domains: dict[int, tuple[AssignmentValue, ...]],
    assignment: dict[int, AssignmentValue],
    state: _OptimizationState,
) -> None:
    """Explore the search tree until exhausted or the extra-node budget ends."""
    if state.limit_reached:
        return
    if not _consume_extra_node_if_allowed(state):
        return

    if len(assignment) == len(variables):
        _consider_solution(problem, assignment, state)
        return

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

    assert selected is not None

    for value in working_domains[selected.course_id]:
        if state.limit_reached:
            return
        if (
            state.found_solution
            and state.extra_nodes_used >= state.max_extra_nodes
        ):
            state.limit_reached = True
            return

        assignment[selected.course_id] = value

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

        if branch_is_viable:
            _search_for_best(
                problem, variables, working_domains, assignment, state
            )

        for course_id, old_values in reversed(trail):
            working_domains[course_id] = old_values
        del assignment[selected.course_id]
        state.backtracks += 1

        if state.limit_reached:
            return
