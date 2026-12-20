# University Examination and Lecture Hall Timetabling System

**Full pipeline: data foundation + Streamlit data-management interface + assignment scheduling data + CSP timetable generation.**

The project contains the SQLite database (SQLAlchemy models + Alembic
migrations), a deterministic synthetic dataset, query/service functions, a
constraint-satisfaction timetable solver, the Streamlit pages that generate and
inspect timetables, and tests.

Implemented timetable-generation pipeline:

- an immutable CSP snapshot loaded from the database (`timetabling/csp/representation.py`);
- initial domains filtered by hall capacity, effective power, and invigilator
  availability (`timetabling/csp/domains.py`);
- hard-constraint checking for student conflicts, middle-digit-1 same-day
  restrictions, hall double-booking, capacity, power, and invigilator coverage
  (`timetabling/csp/constraints.py`);
- chronological backtracking with Minimum Remaining Values (MRV) and Forward
  Checking (`timetabling/csp/search.py`);
- soft-constraint scoring for student breaks, department clustering, and daily
  distribution, plus bounded best-so-far optimisation
  (`timetabling/csp/soft_constraints.py`, `timetabling/csp/optimization.py`);
- automatic generation, persistence, and invigilator assignment
  (`timetabling/services/timetable_runs.py`);
- a Streamlit **Timetables** page for generating and viewing saved runs.

Not implemented yet:

- a manual examination-invigilator assignment page (automatic assignment is part
  of timetable generation; manual assignment is available through
  `services/invigilators.py` only);
- timetable editing, timetable run deletion from the UI, and timetable export.

## Technology

| Tool | Role |
|------|------|
| Python 3.10+ | Language (tested with 3.14) |
| SQLite | The database file (`data/timetabling.db` by default) |
| SQLAlchemy 2.0 | ORM models and queries |
| Alembic | Versioned schema migrations |
| Streamlit | The web user interface (`streamlit_app.py`) |
| pandas | Tabular display in the Streamlit pages |
| pytest | Automated tests |

## Project structure

```
csp/
├── timetabling/                  # application package
│   ├── __init__.py
│   ├── config.py                 # Settings: database URL, period defaults
│   ├── db.py                     # Engine, Session factory, Base, SQLite FK pragma
│   ├── models.py                 # The 14 database tables + relationships
│   ├── domain.py                 # Pure rules: course code parsing, error types
│   ├── seed.py                   # Deterministic synthetic data generation
│   ├── report.py                 # Text tables printed by the scripts
│   ├── csp/                      # Solver-independent CSP model + search/optimisation
│   │   ├── __init__.py
│   │   ├── representation.py     # Immutable SchedulingProblem snapshot + loader
│   │   ├── domains.py            # Capacity, power and invigilator-presence domain filters
│   │   ├── constraints.py        # Hard-constraint checks and violation codes
│   │   ├── search.py             # Backtracking + MRV + Forward Checking
│   │   ├── soft_constraints.py   # Break, department and daily penalties
│   │   └── optimization.py       # Bounded best-so-far optimisation
│   ├── services/                 # Queries and safe mutations (never commit)
│   │   ├── __init__.py
│   │   ├── statistics.py         # Live counts, per-course enrolment, schedulable courses
│   │   ├── students.py           # create / find / search / update / enroll / unenroll / delete
│   │   ├── courses.py            # create / find / search / update / delete (history-aware)
│   │   ├── halls.py              # create / list / update / delete (history-aware)
│   │   ├── academics.py          # faculties and departments
│   │   ├── invigilators.py       # invigilators, explicit availability, exam assignments
│   │   ├── power.py              # hall power defaults / period overrides / effective status
│   │   ├── exam_calendar.py      # days + periods: create / add / update times / delete
│   │   └── timetable_runs.py     # generate, persist, list runs and schedules
│   └── ui/                       # Streamlit layer (no SQL, no business rules)
│       ├── db.py                 # cached engine + short-lived session per action
│       ├── common.py             # flash messages, error translation, delete confirm
│       └── pages/                # dashboard, students, courses, registrations, halls,
│                                 # calendar, invigilators, invigilator_availability,
│                                 # power_availability, timetables
├── streamlit_app.py              # Streamlit entry point (sidebar navigation)
├── migrations/                   # Alembic environment and versions
│   ├── env.py
│   ├── script.py.mako
│   └── versions/
│       ├── 0001_initial_schema.py
│       └── 0002_scheduling_data_add_invigilators_power_and_academic_.py
├── scripts/                      # small command-line entry points
│   ├── init_db.py                # apply migrations (create/upgrade database)
│   ├── seed.py                   # insert synthetic data, print counts
│   ├── counts.py                 # print current counts at any time
│   └── reset_db.py               # delete the development database file (--yes)
├── tests/
│   ├── conftest.py               # private SQLite DB per test (copied from session templates)
│   ├── test_course_code.py       # requirement 16
│   ├── test_seed.py              # requirements 1-6, seed shape, idempotency
│   ├── test_dynamic_counts.py    # requirements 7-12, 14, 15
│   ├── test_integrity.py         # requirement 13 + constraints + FK enforcement
│   ├── test_history_protection.py# requirement 17
│   ├── test_ui_service_support.py# search/update/unenroll/update-period services for the UI
│   ├── test_scheduling_data.py   # faculties/departments, invigilators, availability, power
│   ├── test_csp_foundation.py    # loader, variables, domains and hard constraints
│   ├── test_csp_search.py        # backtracking, MRV and Forward Checking
│   ├── test_csp_soft_constraints.py # break, department and daily penalties
│   ├── test_csp_optimization.py  # bounded optimisation and hard-validity preservation
│   ├── test_timetable_persistence.py # saving solutions and assigning invigilators
│   ├── test_streamlit_app.py     # AppTest smoke tests for every Streamlit page
│   └── test_migrations.py        # Alembic migration == models, seeded 0001 -> head upgrade
├── alembic.ini
├── pytest.ini
├── requirements.txt
├── .gitignore
└── README.md
```

Scripts are run directly (`python scripts/seed.py`). Each one adds the project
root to `sys.path` so `import timetabling` works without installing the package.

## Setup from scratch

### 1. Virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
```

The project lives at `~/Projects/csp`, whose path has no colon, so a normal
in-project virtual environment works.

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Create / upgrade the database (migrations)

```bash
python scripts/init_db.py
```

This runs `alembic upgrade head` programmatically. The database file is
created at `data/timetabling.db` if it does not exist.

Upgrading an existing Stage 2 database: run `python scripts/init_db.py` as
well (optionally copy `data/timetabling.db` first). Migration
`0002_scheduling_data` is additive: existing students, courses, halls, exam
days, periods and the 547 registrations are preserved. It adds the new tables,
nullable `courses.department_id`, and backfills `courses.power_requirement =
'none'` and `halls.default_power_status = 'unreliable'` through server
defaults. Re-running `python scripts/seed.py` afterwards only backfills seed
faculties/departments, invigilators and power data; it never overwrites
existing rows.

### 4. Insert the synthetic dataset

```bash
python scripts/seed.py
```

Optional flags (defaults shown):

```bash
python scripts/seed.py --start-date 2026-01-05   # default: next Monday
python scripts/seed.py --days 17                 # number of exam days
python scripts/seed.py --periods-per-day 4       # periods per new day (default 3)
python scripts/seed.py --include-weekends        # use Sat/Sun too
```

Running it a second time inserts nothing, because every row is looked up by
its natural key first (`student_id`, `course_code`, `hall_name`, `exam_date`,
or the student/course pair).

### 5. Show counts at any time

```bash
python scripts/counts.py
```

### 6. Launch the Streamlit interface

```bash
streamlit run streamlit_app.py
```

Open the URL Streamlit prints (normally `http://localhost:8501`). The sidebar
navigates between Dashboard, Students, Courses, Course Registrations,
Examination Halls, Examination Calendar, Invigilators, Invigilator
Availability, Power Availability and Timetables.

### 7. Run the tests

```bash
python -m pytest
```

Each test creates its own empty SQLite file in pytest's temporary directory,
so tests never touch `data/timetabling.db`.

### 8. Reset the development database

```bash
python scripts/reset_db.py --yes
python scripts/init_db.py
python scripts/seed.py
```

`reset_db.py` only deletes a SQLite *file* and requires `--yes`.

## Configuration

Environment variables (see `timetabling/config.py`):

| Variable | Meaning | Default |
|----------|---------|---------|
| `TIMETABLING_DATABASE_URL` | Full SQLAlchemy URL | not set |
| `TIMETABLING_DB_PATH` | SQLite file path (used if URL not set) | `data/timetabling.db` |
| `TIMETABLING_PERIODS_PER_DAY` | Default periods created for a new exam day | `3` |

The seed numbers live in `timetabling/seed.py` (`SEED_*` constants) and in the
CLI flags. They are **seed defaults, not application limits**.

## Database tables

Fourteen tables, one class each in `timetabling/models.py`.

### 1. `students`
| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | surrogate key |
| `student_id` | VARCHAR(20) UNIQUE | business identifier, e.g. `STU0042` |
| `created_at` | DATETIME | `CURRENT_TIMESTAMP` default |

### 2. `courses`
| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `course_code` | VARCHAR(10) UNIQUE | 3 uppercase letters + 3 digits |
| `course_title` | VARCHAR(200) | |
| `middle_digit` | INTEGER | derived from the code; CHECK `IN (0, 1)` |
| `department_id` | FK → `departments.id` | nullable, `ON DELETE RESTRICT`; set explicitly, never inferred from the code |
| `power_requirement` | VARCHAR + CHECK | `none` / `any_power` / `reliable_power`, default `none` |
| `created_at` | DATETIME | |

CHECK constraints: `course_code GLOB '[A-Z][A-Z][A-Z][0-9][0-9][0-9]'` and
`middle_digit IN (0, 1)`. Python validates the same rules first
(`timetabling/domain.py`) so users get readable errors.

### 3. `student_courses`
| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `student_id` | FK → `students.id` | `ON DELETE CASCADE` |
| `course_id` | FK → `courses.id` | `ON DELETE CASCADE` |
| `registered_at` | DATETIME | |

UNIQUE (`student_id`, `course_id`) — no duplicate registrations.

### 4. `halls`
| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `hall_name` | VARCHAR(120) UNIQUE | |
| `capacity` | INTEGER | CHECK `capacity > 0`, declared manually |
| `default_power_status` | VARCHAR + CHECK | `reliable` / `unreliable` / `backup` / `none`, default `unreliable` |
| `created_at` | DATETIME | |

### 5. `exam_days`
| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `exam_date` | DATE UNIQUE | |
| `created_at` | DATETIME | |

### 6. `exam_periods`
| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `exam_day_id` | FK → `exam_days.id` | `ON DELETE CASCADE` |
| `period_number` | INTEGER | CHECK `> 0`; UNIQUE (`exam_day_id`, `period_number`) |
| `start_time`, `end_time` | TIME | CHECK `end_time > start_time` |

How many periods a day has is **data**, not a schema rule. The seed creates 3;
`create_exam_day(..., periods_per_day=n)` creates any number.

### 7. `timetable_runs`
| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `name` | VARCHAR(120) | |
| `status` | VARCHAR + CHECK | `pending` / `successful` / `failed`, default `pending` |
| `created_at` | DATETIME | |

### 8. `exam_schedules`
| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `timetable_run_id` | FK → `timetable_runs.id` | `ON DELETE CASCADE` |
| `course_id` | FK → `courses.id` | `ON DELETE RESTRICT` |
| `exam_period_id` | FK → `exam_periods.id` | `ON DELETE RESTRICT` |
| `hall_id` | FK → `halls.id` | `ON DELETE RESTRICT` |

- UNIQUE (`timetable_run_id`, `course_id`) — a course appears once per run.
- UNIQUE (`timetable_run_id`, `hall_id`, `exam_period_id`) — a hall hosts at
  most one examination per period within a run.
- UNIQUE (`id`, `timetable_run_id`, `exam_period_id`) — composite target used
  by `exam_invigilators` so an assignment cannot carry a mismatched run/period.

### 9. `faculties`
| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `name` | VARCHAR(120) UNIQUE | |
| `created_at` | DATETIME | |

### 10. `departments`
| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `name` | VARCHAR(120) | |
| `faculty_id` | FK → `faculties.id` | `ON DELETE RESTRICT` |
| `created_at` | DATETIME | |

UNIQUE (`faculty_id`, `name`) — the same department name may exist under
different faculties.

### 11. `invigilators`
| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | surrogate key used by assignments |
| `staff_id` | VARCHAR(40) UNIQUE | indexed business identifier, e.g. `INV001` |
| `full_name` | VARCHAR(160) | |
| `created_at` | DATETIME | |

### 12. `invigilator_availability`
| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `invigilator_id` | FK → `invigilators.id` | `ON DELETE CASCADE` |
| `exam_period_id` | FK → `exam_periods.id` | `ON DELETE CASCADE` |

UNIQUE (`invigilator_id`, `exam_period_id`). Availability is **explicit**: a
row means available for that period, no row means unavailable.

### 13. `hall_power_availability`
| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `hall_id` | FK → `halls.id` | `ON DELETE CASCADE` |
| `exam_period_id` | FK → `exam_periods.id` | `ON DELETE CASCADE` |
| `status` | VARCHAR + CHECK | one of the four `PowerStatus` values |

UNIQUE (`hall_id`, `exam_period_id`) — at most one period-specific override
per hall and period. Effective power = override row if present, otherwise
`halls.default_power_status`.

### 14. `exam_invigilators`
| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `exam_schedule_id` | FK (composite) → `exam_schedules` | `(exam_schedule_id, timetable_run_id, exam_period_id)`, `ON DELETE CASCADE` |
| `invigilator_id` | FK → `invigilators.id` | `ON DELETE RESTRICT` (history protection) |
| `timetable_run_id` | INTEGER | copied from the schedule; part of the composite FK |
| `exam_period_id` | INTEGER | copied from the schedule; part of the composite FK |

- UNIQUE (`exam_schedule_id`, `invigilator_id`) — the same invigilator cannot
  be listed twice on one examination.
- UNIQUE (`timetable_run_id`, `invigilator_id`, `exam_period_id`) — within one
  timetable run an invigilator cannot supervise two examinations in the same
  period. Different runs are independent history.
- Several different invigilators may be assigned to one examination.

## Relationships

| Relationship | Type | How it is modelled |
|--------------|------|--------------------|
| Students ↔ Courses | many-to-many | `student_courses` join table (mapped class with `registered_at`) |
| Exam Days → Exam Periods | one-to-many | `ExamDay.periods` / `ExamPeriod.exam_day` |
| Timetable Runs → Exam Schedules | one-to-many | `TimetableRun.schedules` / `ExamSchedule.timetable_run` |
| Courses → Exam Schedules | one-to-many | `Course.exam_schedules` / `ExamSchedule.course` |
| Halls → Exam Schedules | one-to-many | `Hall.exam_schedules` / `ExamSchedule.hall` |
| Exam Periods → Exam Schedules | one-to-many | `ExamPeriod.exam_schedules` / `ExamSchedule.exam_period` |
| Faculties → Departments | one-to-many | `Faculty.departments` / `Department.faculty` |
| Departments → Courses | one-to-many | `Department.courses` / `Course.department` |
| Invigilators ↔ Exam Periods (availability) | many-to-many via `invigilator_availability` | `Invigilator.availability` / `ExamPeriod.invigilator_availability` |
| Invigilators → Exam Schedules (assignments) | many-to-many via `exam_invigilators` | `ExamSchedule.invigilator_assignments` / `Invigilator.assignments` |
| Halls ↔ Exam Periods (power overrides) | one-to-many via `hall_power_availability` | `Hall.power_availability` / `ExamPeriod.power_availability` (row = `HallPowerAvailability`) |

## Key design decisions

1. **The database is the source of truth for counts.** No count is stored in a
   column or a constant. `services/statistics.py` runs SQL aggregates
   (`COUNT`, `NOT EXISTS`, `GROUP BY`) at call time, so an insert or delete is
   visible in the very next query. No caching layer exists to go stale.

2. **SQLite foreign keys must be switched on per connection.**
   `PRAGMA foreign_keys=ON` runs on every connect in `db.py`. Without it SQLite
   silently ignores `ON DELETE CASCADE`/`RESTRICT`, and the history protection
   would not exist at database level. `test_foreign_keys_are_enforced` proves it.

3. **Deletion policies (safety over convenience).**
   - *Delete student* → their `student_courses` rows disappear (CASCADE);
     courses remain.
   - *Delete course* → allowed only if it is not in a saved timetable;
     registrations are removed, the course disappears. If any `exam_schedules`
     row references it, the service raises `HistoricalRecordError`; SQLite's
     `RESTRICT` blocks it too.
   - *Delete hall* → same protection as a course.
   - *Delete exam day* → allowed only when none of its periods is used by a
     saved timetable; its periods are removed with it (CASCADE).
   - *Delete timetable run* → explicitly removes its schedules (CASCADE),
     after which the run's courses/halls/days become deletable again.
   - *Delete invigilator* → allowed only if no saved `exam_invigilators` row
     references them (`HistoricalRecordError` + `ON DELETE RESTRICT`);
     availability rows disappear by CASCADE.
   - *Faculties and departments* → deletion is blocked at database level while
     dependent departments/courses exist (`ON DELETE RESTRICT`); creation and
     listing are exposed through `services/academics.py` and the seed, with no
     separate Streamlit management page yet.

4. **Validation in two layers.** The service layer checks first and raises a
   readable error (`InvalidCourseCodeError`, `DuplicateEnrollmentError`,
   `HistoricalRecordError`, ...). The database constraints are the hard
   guarantee: even raw SQL cannot store a duplicate enrolment, a bad course
   code, or orphan timetable rows.

5. **Alembic instead of `create_all` for the app.** The schema is created by
   `0001_initial_schema.py` and extended by `0002_scheduling_data_...py`;
   `migrations/env.py` uses `render_as_batch=True` because SQLite cannot alter
   constraints in place. Batch rebuilds run with SQLite foreign keys OFF in
   the migration engine so dropping a parent table during a rebuild does not
   cascade-delete child rows (the regression is covered by
   `test_upgrade_from_seeded_0001_preserves_rows_and_backfills_defaults`).
   The application engine still turns `PRAGMA foreign_keys=ON` on every
   connection. Deterministic constraint names (`NAMING_CONVENTION` in `db.py`)
   are what batch migrations rely on.

5a. **Scheduling data rules.**
   - Invigilator availability is explicit: a row in
     `invigilator_availability` means available; absence means unavailable.
     The assignment service rejects unavailable invigilators, duplicate
     assignments and simultaneous supervision of two exams in the same period
     of the same timetable run. These are application rules plus database
     constraints, and the CSP solver and persistence services use the same rules.
   - Power status has four values (`reliable`, `unreliable`, `backup`, `none`).
     Halls default to `unreliable`; a period override row replaces that default
     for one period. Courses declare `none`, `any_power` or `reliable_power`.
   - Departments are explicit on courses (`courses.department_id`), never
     derived from a course code. A course may remain unassigned.

6. **Services never commit.** Every service function takes a `Session`, calls
   `flush()` to surface constraint errors early, and leaves `commit()` to the
   caller (usually `session_scope`). Tests and scripts control the transaction.

7. **Why the course-code format is strict.** "The middle digit" is only
   unambiguous when the numeric part has an odd length, so the pattern is
   three letters + three digits (`^[A-Z]{3}[0-9]{3}$`): `CSC312 → 1`,
   `CSC302 → 0`, `EEE413 → 1`. Codes whose middle digit is not 0 or 1 (e.g.
   `CSC321 → 2`) are rejected because no scheduling rule exists for them. Both
   rules are edited in `domain.py` plus the CHECK constraints if the format
   ever changes.

## Initial synthetic dataset

`python scripts/seed.py` creates:

- 100 students (`STU0001` … `STU0100`),
- 20 courses across CSC, EEE, MTH, PHY and STA; 18 with a non-zero
  "popularity weight" and 2 with weight 0 (intentionally empty),
- 5 halls with different capacities: 400, 250, 150, 90, 45,
- 17 examination days (weekdays by default, starting from `--start-date`,
  default next Monday),
- 3 periods per day → 51 periods, at 09:00–11:00, 12:00–14:00, 15:00–17:00,
- 2 faculties and 5 departments; all 20 seed courses are explicitly assigned
  to a department and a power requirement (CSC/PHY `any_power`, EEE
  `reliable_power`, MTH/STA `none`),
- 5 halls with default power statuses (`reliable`, `reliable`, `unreliable`,
  `backup`, `none`) plus 4 deterministic period-specific overrides,
- 12 invigilators (`INV001`–`INV012`) with 510 explicit availability rows
  (all 51 periods except roughly one in six unavailable per invigilator).

Registrations are produced by weighted sampling without replacement with a
fixed random seed (`SEED_RANDOM_SEED = 20260101`): each student takes 4–7
courses, popular courses fill up while small courses get a few students, and
every course with a non-zero weight is guaranteed at least one student so
only the two weight-0 courses stay empty. Generated data is fictional.

### Actual counts after seeding

```
Seed run
  students created / skipped : 100 / 0
  courses  created / skipped : 20 / 0
  halls    created / skipped : 5 / 0
  exam days created / skipped: 17 / 0 (+51 periods)
  faculties created / skipped: 2 / 0
  departments created / skipped: 5 / 0
  invigilators created / skipped: 12 / 0
  availability created / skipped: 510 / 0
  power overrides created / skipped: 4 / 0
  enrolments created / skipped: 547 / 0

Database counts (read live from the database)
  Students                                  100
  Courses                                    20
    courses with registered students         18
    courses without registered students       2
  Halls                                       5
  Examination days                           17
  Examination periods                        51
  Student-course registrations              547
```

Per-course enrolment from the seed: `CSC301: 58`, `CSC311: 45`, `CSC302: 42`,
`CSC305: 42`, `CSC312: 40`, `CSC310: 38`, `CSC314: 38`, `EEE301: 31`,
`MTH301: 31`, `EEE311: 30`, `MTH311: 26`, `EEE313: 24`, `MTH315: 22`,
`EEE305: 21`, `STA301: 20`, `PHY311: 15`, `PHY301: 14`, `STA311: 10`,
`CSC318: 0`, `EEE314: 0`.

## Dynamic counts and the course inclusion rule

```python
from timetabling.db import open_database, session_scope
from timetabling.services import statistics, students, courses

_engine, factory = open_database()
with session_scope(factory) as session:
    overview = statistics.get_overview(session)   # all headline counts
    rows = statistics.enrollment_counts(session)  # per-course, includes zeros
    empty = statistics.courses_without_enrollments(session)
    eligible = statistics.schedulable_courses(session)  # rule: >= 1 student

    students.create_student(session, "STU9001")   # count becomes 101
```

- `schedulable_courses` returns courses with at least one registered student;
  the CSP loader (`load_scheduling_problem`) builds its variables using the
  same rule.
- Empty courses stay in `courses` until an administrator deletes them; they
  are excluded, never auto-deleted.
- Adding a day calls `create_exam_day`, which inserts the day and its
  configured number of periods in one transaction. Deleting uses
  `delete_exam_day`, which refuses if history exists.

## Streamlit interface

`streamlit_app.py` is the only entry point. Pages live in
`timetabling/ui/pages/` and never contain SQL or scheduling rules; they call
the same `timetabling.services` functions the scripts and tests use.

| Page | What it does |
|------|--------------|
| Dashboard | Live counts for students, courses, courses with/without registrations, registrations, halls, exam days and exam periods; flags empty courses |
| Students | Search by ID, add, inspect registered courses, rename (edit), delete with confirmation |
| Courses | Search by code/title, add (validated code, explicit department, power requirement), edit title/department/power requirement; code locked once a saved timetable uses it, delete with confirmation, zero-registration flag |
| Course Registrations | Pick a student, multi-select available courses to register, remove one registration; duplicates rejected; enrolment counts refresh immediately |
| Examination Halls | Add a hall with capacity and default power status, edit name/capacity/default power status, delete when no saved timetable uses it |
| Examination Calendar | Add days with any number of periods, add/edit periods, delete days when history permits |
| Invigilators | Search by staff ID/name, add, edit, delete with confirmation; shows availability and saved-assignment counts; assigned invigilators are history-protected |
| Invigilator Availability | Pick an invigilator, view all periods, set explicit available periods one examination day at a time (checked = available, unchecked = unavailable) |
| Power Availability | Pick a hall, change its default power status, view effective power for every period, set or clear one period's override |
| Timetables | Enter a run name, choose Backtracking Search or Optimised Search (with an extra-node budget), generate and save a timetable, view search statistics and soft-constraint scores, and inspect saved runs with dates, periods, times, courses, halls and assigned invigilators |

Transactions: each page action opens one short-lived session through
`timetabling.ui.db.session_scope` (commit on success, rollback on error). The
engine is cached once per Streamlit process with `st.cache_resource`, so every
rerun reads fresh figures from the database rather than a stored total.

## CSP solver and timetable generation

The solver lives in `timetabling/csp/` and is detached from the database once
the data has been loaded. `timetabling/csp/representation.py` reads the tables
into an immutable, deterministically ordered `SchedulingProblem`:

- **Variables:** courses with at least one registration (empty courses are
  excluded, matching `statistics.schedulable_courses`).
- **Values:** `(period_id, hall_id)` pairs.
- **Assignment:** exactly one value for every schedulable course.
- **Calendar validation:** periods on the same day must not overlap; the loader
  raises `SchedulingDataError` if they do.
- **Effective power:** `SchedulingProblem.effective_power()` uses a
  `hall_power_availability` override if present, otherwise the hall's
  `default_power_status`.

### Initial domains

`timetabling/csp/domains.py` builds each course's initial domain by keeping
only `(period, hall)` pairs that satisfy three unary rules:

1. The period has at least one available invigilator.
2. The hall capacity is at least the course enrollment.
3. The hall's effective power status meets the course requirement.

Power compatibility is defined by `_POWER_ACCEPTANCE`:

| Course requirement | Accepted effective statuses |
|--------------------|-----------------------------|
| `none` | `reliable`, `unreliable`, `backup`, `none` |
| `any_power` | `reliable`, `backup`, `unreliable` (not `none`) |
| `reliable_power` | `reliable`, `backup` |

### Hard constraints

`timetabling/csp/constraints.py` provides both incremental candidate checking
(`check_candidate`) and complete-assignment checking
(`check_complete_assignment`). Structured `Violation` records carry one of
these codes:

| Rule | Hard-constraint code |
|------|----------------------|
| Period must exist | `invalid_period` |
| Hall must exist | `invalid_hall` |
| Hall must fit enrollment | `hall_capacity` |
| Effective power must satisfy requirement | `power_requirement` |
| Shared student cannot have overlapping examinations | `student_time_conflict` |
| Shared student cannot take two middle-digit-1 courses on the same day | `middle_digit_same_day` |
| Hall cannot host overlapping examinations | `hall_double_booking` |
| Examinations in a period cannot exceed available invigilators | `invigilator_shortage` |
| Every schedulable course must be assigned | `unassigned_course` |
| Assignment contains no non-schedulable course | `unknown_course` |

The CSP enforces invigilator **count** per period. The specific invigilator
identities are assigned later during persistence.

### Backtracking with MRV and Forward Checking

`timetabling/csp/search.py` implements chronological depth-first backtracking:

- **MRV (Minimum Remaining Values):** at each node, select the unassigned course
  with the smallest current working domain; ties go to the alphabetically
  earliest course code.
- **Forward Checking:** after tentatively assigning a course, prune every
  remaining unassigned course's working domain using `check_candidate`. If any
  domain becomes empty, the branch fails immediately.
- **Trail restoration:** removed domain values and the tentative assignment are
  restored when a branch fails.
- **Final check:** a complete assignment is checked again with
  `check_complete_assignment` before success is returned.
- **Counters:** `nodes_visited` counts non-leaf recursive calls;
  `backtracks` counts failed value attempts, including attempts rejected
  immediately by Forward Checking.

`backtracking_search()` returns the first hard-valid timetable. It does not
score or optimise soft constraints.

### Soft constraints and bounded optimisation

`timetabling/csp/soft_constraints.py` scores complete assignments; soft rules
never make a timetable legal or illegal. All penalties are lower-is-better:

- **Student break penalty:** for each student's consecutive same-day
  examinations, add `max(0, 60 - gap_minutes)`, where the gap runs from the
  previous examination's end to the next one's start.
- **Department penalty:** for each `(department, day)`, add
  `count * (count - 1) // 2` (the number of same-department course pairs placed
  on that day).
- **Daily penalty:** for each examination day, add `count * count`, encouraging
  an even spread of examinations across days.
- **Total:** `1.0 * (break + department + daily)`; weights are currently fixed
  and equal.

`timetabling/csp/optimization.py` implements bounded best-so-far optimisation
with the same variable ordering, domain order, Forward Checking and hard checks
as backtracking:

- The first hard-valid solution is found without consuming budget.
- After that, each additional recursive search call consumes one unit of
  `max_extra_nodes` (default `10_000`).
- Only a strictly lower soft total replaces the current best; equal scores keep
  the earlier solution.
- When the budget runs out, search stops and returns the best assignment found
  so far with `optimization_limit_reached = True`. This is a valid timetable,
  but it is **not guaranteed to be globally optimal**.
- A zero budget returns the first hard-valid solution without exploring
  alternatives.

### Saving a timetable

`timetabling/services/timetable_runs.py` orchestrates generation and
persistence:

- **`generate_timetable(session, run_name, optimise=False, max_extra_nodes=10_000)`**
  loads the scheduling problem once, runs either `backtracking_search` or
  `optimize_timetable`, and returns `GenerationOutcome(result, run)`.
  Failed solver results create no run and save nothing.
- **`persist_timetable_solution(...)`** verifies the result is successful and
  covers exactly the scheduling problem's courses. Inside a savepoint
  (`session.begin_nested()`), it creates a `pending` run, writes `ExamSchedule`
  rows in course-code order, and assigns one invigilator per examination:
  the first available invigilator ordered by `staff_id` who has not already
  been used in that period of the run. If any assignment fails, the savepoint
  rolls back, leaving no partial run, schedules, or assignments. The run is
  marked `successful` only after every schedule and assignment is saved.
- Services never commit. The Streamlit page calls generation inside
  `session_scope()`, which commits on success, rolls back on error, and closes
  the session.
- **`list_run_schedules(session, run_id)`** returns `RunSchedule` rows ordered
  by examination date, period number, course code and hall name, with assigned
  invigilators ordered by staff ID.

### Current limitations

- The optimiser is bounded and may stop at a best-so-far solution when the
  budget is reached; it does not prove global optimality in that case.
- Backtracking has exponential worst-case time and no timeout.
- Forward Checking is one-pass pruning, not full arc consistency.
- Soft-constraint weights are fixed equal weights mixing different units
  (minutes, pairs, squared counts).
- Generated timetables receive one invigilator per examination using
  deterministic first-fit; there is no workload-fairness objective.
- Solver failure is not persisted as a `failed` run: `TimetableStatus.FAILED`
  exists in the schema, but generation currently creates runs only on success.
- There is no UI for manual invigilator assignment, timetable editing, run
  deletion, or export.

### Where each rule is implemented

| Concern | Implementation |
|---------|----------------|
| Student's courses and shared-student intersections | `student_courses` loaded into `CourseVariable.student_ids` |
| Two middle-digit-1 courses on one day | `CourseVariable.middle_digit` + `MIDDLE_DIGIT_SAME_DAY` in `constraints.py` |
| Hall capacity vs demand | `halls.capacity` vs `CourseVariable.enrollment`; `HALL_CAPACITY` |
| One course per run | UNIQUE (`timetable_run_id`, `course_id`) on `exam_schedules` |
| One exam per hall per period | UNIQUE (`timetable_run_id`, `hall_id`, `exam_period_id`) on `exam_schedules` |
| Which courses to schedule | `load_scheduling_problem` / `statistics.schedulable_courses` exclude empty courses |
| Invigilator must be available for the exam period | `invigilator_availability` row required by domain filtering and `assign_invigilator` |
| Invigilator cannot supervise two exams at once in a run | UNIQUE (`timetable_run_id`, `invigilator_id`, `exam_period_id`) + `assign_invigilator` |
| Multiple invigilators per examination | `exam_invigilators` rows, unique per (`exam_schedule_id`, `invigilator_id`) |
| Hall power usable in a period | `services/power.py: effective_power_status` (override else hall default) and `SchedulingProblem.effective_power` |
| Course needs power | `courses.power_requirement` (`none` / `any_power` / `reliable_power`) |
| Department spread | `courses.department_id` → `departments.faculty_id`; `courses.department_id` is explicit, never inferred from code |
