"""Course code validation and middle-digit extraction (requirement 16)."""

from __future__ import annotations

import pytest
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError

from timetabling.domain import (
    InvalidCourseCodeError,
    middle_digit_of,
    parse_course_code,
)
from timetabling.models import Course
from timetabling.services import courses as course_service


@pytest.mark.parametrize(
    ("raw_code", "expected_code", "expected_digit"),
    [
        ("CSC312", "CSC312", 1),  # the examples from the specification
        ("CSC314", "CSC314", 1),
        ("CSC302", "CSC302", 0),
        ("EEE413", "EEE413", 1),
        ("  csc312  ", "CSC312", 1),  # spaces and lower case are normalised
        ("MTH301", "MTH301", 0),
    ],
)
def test_middle_digit_is_extracted_from_the_numeric_part(raw_code, expected_code, expected_digit):
    code, digit = parse_course_code(raw_code)

    assert code == expected_code
    assert digit == expected_digit
    assert middle_digit_of(raw_code) == expected_digit


@pytest.mark.parametrize(
    "bad_code",
    [
        "",
        "   ",
        "CSC31",  # too few digits
        "CSC3121",  # too many digits
        "CS312",  # too few letters
        "CSC 312",  # space inside the code
        "312CSC",  # digits before letters
        "CSC3I2",  # letter I instead of digit 1
        "CSC-312",  # punctuation
        "CSC312A",  # trailing letter
    ],
)
def test_invalid_course_codes_are_rejected(bad_code):
    with pytest.raises(InvalidCourseCodeError):
        parse_course_code(bad_code)


def test_unsupported_middle_digit_is_rejected_with_a_clear_message():
    # CSC321 is well-formed, but its middle digit is 2 and no scheduling rule
    # exists for it, so the system refuses it instead of guessing.
    with pytest.raises(InvalidCourseCodeError, match="middle digit 2"):
        parse_course_code("CSC321")


def test_create_course_derives_the_middle_digit_and_rejects_bad_codes(session):
    course = course_service.create_course(session, "csc312", "Database Systems")
    assert course.course_code == "CSC312"
    assert course.middle_digit == 1

    with pytest.raises(InvalidCourseCodeError):
        course_service.create_course(session, "CSC32", "Broken Code")


def test_database_also_rejects_invalid_course_rows(session):
    """The CHECK constraints hold even when the service layer is bypassed."""
    with pytest.raises(IntegrityError):
        session.execute(
            insert(Course).values(course_code="bad-code", course_title="x", middle_digit=0)
        )
    session.rollback()

    with pytest.raises(IntegrityError):
        session.execute(
            insert(Course).values(course_code="CSC301", course_title="x", middle_digit=2)
        )
    session.rollback()
