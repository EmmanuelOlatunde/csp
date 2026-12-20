"""CSP foundation, MRV backtracking search, Forward Checking and soft scoring.

The foundation (data loading, variables, domains and hard constraints) is
solver-independent. :mod:`timetabling.csp.search` adds chronological
backtracking with Minimum Remaining Values (MRV) variable selection and
Forward Checking on top. :mod:`timetabling.csp.soft_constraints` scores
completed assignments, and :mod:`timetabling.csp.optimization` provides a
bounded best-so-far search over hard-valid assignments.
"""

from .constraints import (
    HardConstraint,
    Violation,
    check_candidate,
    check_complete_assignment,
)
from .domains import build_domain, build_initial_domains, power_satisfies
from .representation import (
    AssignmentValue,
    CourseVariable,
    HallOption,
    PeriodSlot,
    SchedulingDataError,
    SchedulingProblem,
    load_scheduling_problem,
)
from .optimization import optimize_timetable
from .search import SearchResult, backtracking_search
from .soft_constraints import (
    MIN_STUDENT_BREAK_MINUTES,
    SoftScore,
    evaluate_soft_constraints,
)

__all__ = [
    "MIN_STUDENT_BREAK_MINUTES",
    "AssignmentValue",
    "CourseVariable",
    "HallOption",
    "HardConstraint",
    "PeriodSlot",
    "SchedulingDataError",
    "SchedulingProblem",
    "SearchResult",
    "SoftScore",
    "Violation",
    "backtracking_search",
    "build_domain",
    "build_initial_domains",
    "check_candidate",
    "check_complete_assignment",
    "evaluate_soft_constraints",
    "load_scheduling_problem",
    "optimize_timetable",
    "power_satisfies",
]
