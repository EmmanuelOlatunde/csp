"""Pure business rules that do not need a database.

Keeping them here means they can be unit-tested without SQLite, and both the
service layer and the seed script validate course codes the same way.

Course code format
------------------
``^[A-Z]{3}[0-9]{3}$`` - three letters, then three digits, e.g. ``CSC312``.
The middle digit is the **second digit** of the numeric part:

    CSC312 -> digits "312" -> middle digit 1
    CSC314 -> digits "314" -> middle digit 1
    CSC302 -> digits "302" -> middle digit 0
    EEE413 -> digits "413" -> middle digit 1

Why exactly three digits? Because "the middle digit" is only unambiguous for
an odd number of digits. If the institution uses four-digit codes later, this
pattern and ``parse_course_code`` are the only two places to change; the
``middle_digit`` column and the CSP rules stay the same.
"""

from __future__ import annotations

import re

COURSE_CODE_PATTERN = re.compile(r"^(?P<prefix>[A-Z]{3})(?P<digits>[0-9]{3})$")
# The scheduling rules only define behaviour for middle digits 0 and 1.
SUPPORTED_MIDDLE_DIGITS = frozenset({0, 1})


class InvalidCourseCodeError(ValueError):
    """Raised when a course code does not match the documented format."""


class DuplicateRecordError(ValueError):
    """Raised when a natural key (student_id, course_code, ...) already exists."""


class DuplicateEnrollmentError(DuplicateRecordError):
    """Raised when a student is registered twice for the same course."""


class RegistrationNotFoundError(ValueError):
    """Raised when a registration to remove does not exist."""


class HistoricalRecordError(RuntimeError):
    """Raised when a deletion would destroy an already generated timetable.

    Deletions are blocked instead of cascading, so an administrator must
    explicitly delete the timetable run first. Nothing disappears silently.
    """


def normalize_course_code(raw_code: str) -> str:
    """Trim surrounding spaces and upper-case the code before validation."""
    if not isinstance(raw_code, str):
        raise InvalidCourseCodeError(f"Course code must be text, got {type(raw_code).__name__}.")
    return raw_code.strip().upper()


def parse_course_code(raw_code: str) -> tuple[str, int]:
    """Validate a course code and return ``(normalized_code, middle_digit)``.

    Raises:
        InvalidCourseCodeError: if the code is not three letters + three digits,
            or if its middle digit is not one of the supported values (0 or 1).
            The database has the same rule as a CHECK constraint.
    """
    code = normalize_course_code(raw_code)
    match = COURSE_CODE_PATTERN.match(code)
    if match is None:
        raise InvalidCourseCodeError(
            f"Invalid course code {raw_code!r}. Expected three letters followed by "
            "three digits, for example CSC312."
        )
    digits = match.group("digits")
    middle_digit = int(digits[1])
    if middle_digit not in SUPPORTED_MIDDLE_DIGITS:
        raise InvalidCourseCodeError(
            f"Course code {code!r} has middle digit {middle_digit}. "
            "Only middle digits 0 and 1 are supported."
        )
    return code, middle_digit


def middle_digit_of(raw_code: str) -> int:
    """Convenience wrapper when only the digit is needed."""
    return parse_course_code(raw_code)[1]
