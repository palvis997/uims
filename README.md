# UIMS

UIMS is a Django application using PostgreSQL for student, academic, and
lecturer workflows. Keep the existing database and migration history: make
schema changes with new Django migrations and review them before applying.

## Local setup on Windows

Copy `.env.example` to `.env` for a local environment-variable template.
The application reads process environment variables directly; use a separate
PowerShell setup script or your deployment platform's secret manager to export
the values. Never commit a populated `.env` file.

Activate the project's virtual environment, then set the Django key and
PostgreSQL password in the current PowerShell session. The password prompt
does not echo the entered password:

```powershell
$env:DJANGO_SECRET_KEY = python -c "import secrets; print(secrets.token_urlsafe(64))"
$securePassword = Read-Host "PostgreSQL password for uims_user" -AsSecureString
$pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
try {
    $env:UIMS_DB_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
}
python manage.py check
```

The generated Django key and entered database password are available only in
that PowerShell window. For repeated local use, configure them as Windows user
environment variables. Never add their values to source control or paste them
into chat.

Database connection settings can be overridden with these environment
variables:

| Variable | Local default |
| --- | --- |
| `UIMS_DB_NAME` | `uims_db` |
| `UIMS_DB_USER` | `uims_user` |
| `UIMS_DB_PASSWORD` | No default; enter it in the environment |
| `UIMS_DB_HOST` | `localhost` |
| `UIMS_DB_PORT` | `5432` |

Start the development server with:

```powershell
python manage.py runserver
```

## Tests

Tests use a separate PostgreSQL database. The database role must be allowed to
create the Django test database, or an administrator can create the dedicated
database once:

```powershell
psql -U postgres -d postgres -c "CREATE DATABASE test_uims_db OWNER uims_user;"
```

Run the test suite with:

```powershell
python manage.py test --keepdb
```

`--keepdb` reuses that test database. It does not direct tests to the normal
`uims_db` database.

## Database backups and migrations

Treat the existing PostgreSQL database and migration history as production
data. Do not delete, rewrite, or fake an applied migration to resolve schema
drift. Make schema changes with a new migration, review the SQL and migration
plan, and obtain approval from the database owner before applying changes.

Before a planned schema change, dump the target database to a location whose
access is restricted to authorized users. The example creates a local
directory; verify its Windows permissions before storing a backup there.
`pg_dump` prompts for the PostgreSQL password; do not put it in the command
line:

```powershell
New-Item -ItemType Directory -Force .\backups
pg_dump -U uims_user -h localhost -p 5432 -F c `
    -f .\backups\uims-before-migration.dump uims_db
pg_restore --list .\backups\uims-before-migration.dump
```

Keep backups access-controlled and outside source control. Confirm the backup
can be restored into a separate, isolated database before relying on it. Never
test a restore over the live database.

For a model change, first check the application and existing migration state,
then generate and review a new migration. Substitute the actual application
and migration names for the examples below:

```powershell
python manage.py check
python manage.py showmigrations
python manage.py makemigrations academics
python manage.py sqlmigrate academics 0003_example
python manage.py migrate --plan
```

Use the migration name created by `makemigrations` instead of the illustrative
`0003_example`. Run the relevant tests and review the generated migration and
complete plan before deployment. `migrate --plan` only displays pending
operations; it does not apply them. Apply an approved migration only after a
verified backup and an explicit go-ahead from the database owner. Do not use
`--fake`/`--fake-initial` to bypass a mismatch without a reviewed recovery
plan.

## Academic results and GPA

Lecturers calculate final course results after every assessment for the
course and academic semester has been published, published marks exist for
every eligible registration, and the total assessment weight is exactly
100%. A registrar or administrator publishes the calculated results for
students.

Semester and cumulative GPA are credit-hour-weighted averages of published
course-result grade points; failed grades are included. Course attempts remain
separate academic records. The repeat-course policy is configured in Django
admin under **Course repeat policies**. Until an administrator configures the
approved latest-attempt policy, a cumulative GPA involving repeated courses is
flagged for review instead of silently choosing a grade.

Lecturers can view attendance summaries and session details for their assigned
courses, filtered by an inclusive date range. Registrars and administrators
can review active course assignments. Attendance rates count present and late
records as attended and exclude excused records from the denominator. Separate
summary and detail CSV downloads are available; CSV text cells are protected
against spreadsheet formula injection.

Active registrars and administrators can open the enrolment report at
`/students/reports/enrolment/`. It provides per-course counts by registration
status and a paginated student roster, with academic semester, programme,
study-year, course, and status filters plus separate summary and roster CSV
downloads. Registration records do not currently link directly to an
`AcademicSemester`; the report therefore matches the registration timestamp
within that semester's start/end date window and its semester number. Existing
records outside that window are not included.

## Fees and registration

Finance officers create a fee schedule for each programme, academic semester,
and study year. The first valid course-registration submission issues an
invoice; opening the registration page does not create financial records.
Registration requires confirmed net payments (payments less processed
refunds) equal to at least 60% of the semester invoice. Confirmed overpayments
are carried forward to the student's next invoice. Fee schedules attached to
invoices and recorded payment/refund entries are protected from editing or
deletion. Students can review their statements from the finance account page.

Active Finance officers and administrators can use the semester finance report
at `/finance/reports/semester/`, filtered by semester, programme, and study
year, with a browser view and CSV download. Invoice balances are current
account balances: all recorded payments and processed refunds are applied
oldest-invoice-first, including carry-forward credit. Payment and refund
activity is reported separately by transaction date within the selected
semester's date window; it is not represented as an allocation to that
semester's invoices. CSV text values are protected against spreadsheet formula
injection.

## Read-only REST API

The initial version exposes authenticated, read-only student resources:

| Endpoint | Data |
| --- | --- |
| `GET /api/v1/students/me/` | The authenticated student's basic profile |
| `GET /api/v1/students/me/results/` | The student's published final course results |
| `GET /api/v1/students/me/gpa/` | Cumulative and semester GPA summaries |
| `GET /api/v1/students/me/finance/` | The student's invoices, confirmed payments, and refunds |

These endpoints use Django session authentication and only return records
belonging to the logged-in student. They do not accept writes or expose
unpublished results. Any future API write endpoint must retain authentication
and authorization checks and use CSRF protection for session-authenticated
requests.

## Library circulation

Students and active lecturers can search paginated catalog results, open book
details, reserve unavailable books, cancel their own waiting or ready
reservations, and view their private
borrowing, reservation, and fine history at `/library/account/`. Librarians
can review all loans at `/library/loans/history/`; borrower history is private,
and the circulation-history view supports searchable, paginated records.
Librarians can filter loans by active, returned, or overdue status and record
returns through the existing audited circulation workflow. Borrowers can filter
their own history and renew eligible loans through the existing renewal service.
Librarians can review the reservation queue in FIFO order, including collection
deadlines.
The librarian-only `/library/reports/` page summarizes live circulation,
overdue loans, fines, reservations, and borrowing trends; circulation history
can be exported as a formula-safe CSV.
Library staff manage categories, books, copy barcodes, checkouts, returns,
policy, and fine payments or waivers. The initial policy is a 14-day loan,
one active copy per borrower, up to three renewals, and KES 100 per overdue
day. Reservations keep the two-day collection period. Overdue loans must be
returned before renewal; the fine is assessed on return. Unpaid fines block
further checkouts until paid or waived. Fine entries are an auditable library
ledger and are separate from finance-account payments.
Each recorded fine payment or waiver has a printable, ledger-backed receipt
record at `/library/fines/transactions/<id>/receipt/`. Borrowers can access
only records tied to their own loans; library staff can view all receipts.

Librarians can search registered physical copies at `/library/copies/labels/`
and print Code 128 and QR labels without creating new barcode values. The QR
code encodes an internal `uims-library-copy:` identifier, not a login URL.
Install the optional label-generation packages in the UIMS virtual environment
with:

```powershell
.\.venv\Scripts\python.exe -m pip install -r .\library\requirements-barcode.txt
```

The standalone LibraryHub SQLite file can be audited without modifying it:

```powershell
.\.venv\Scripts\python.exe .\manage.py import_libraryhub --source "C:\Users\USER\Desktop\library_source\library_project\db.sqlite3"
```

The command is dry-run by default. It can import eligible book metadata by
ISBN with `--commit`; it does not create physical copies or import standalone
accounts, members, loans, reservations, fines, or payments. Review its report
before using `--commit`. The source SQLite database is opened read-only.

## Notifications

The in-app inbox is available to signed-in users at `/notifications/`. It
contains recipient-scoped notices for course registration, published grades,
finance payments and refunds, library due/overdue reminders, and timetable
changes or cancellations. Users can mark notices read individually or in
bulk. Library due and overdue notices are generated by
`python manage.py send_library_due_notifications`; configure the host's task
scheduler to run this command daily. Opening the inbox does not generate
reminders.

## Timetable

The timetable uses recurring weekly slots within the current academic
semester. Registrars and administrators manage rooms and schedule slots
against existing lecturer course assignments and programme offerings,
including future semesters.
Overlaps are rejected for a room, a lecturer, or any shared
programme/year/semester cohort. Students see active slots only for their
registered courses; lecturers see slots for their assignments. Class
cancellations require a reason and are retained rather than deleted.

## Administration

Active administrator staff can open the role-protected workspace at
`/administration/`. It links to the existing Django administration, enrolment
and finance reports, finance account tools, library, and timetable workspaces.
Django administration continues to enforce each user's assigned model
permissions; the workspace does not bypass those checks or provide a separate
data-editing path.

## Accommodation

The accommodation module records hostels, blocks, rooms, and individually
numbered beds through Django administration. Inventory records are
deactivated rather than deleted, and child records protect their parent
records. Accommodation staff should be active staff accounts and receive only
the required accommodation model permissions.

Active students can submit one housing application per current or future
academic semester, with an optional active-hostel preference, at
`/accommodation/`. They can view only their own application history. Authorized
accommodation staff review applications in Django admin; decisions record the
reviewer, time, and applicant-facing note. Reopening an application preserves
the same student/semester record. Approval is not a bed reservation or
allocation. Bed allocation, fees, maintenance requests, and hostel complaints
are not yet implemented.

## Production configuration

Set these variables in the hosting platform's secret/configuration manager;
do not use the development fallback:

| Variable | Purpose |
| --- | --- |
| `DJANGO_DEBUG=False` | Disable debug mode |
| `DJANGO_SECRET_KEY` | Strong, unique Django secret |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated production host names |
| `UIMS_DB_PASSWORD` | PostgreSQL password |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Comma-separated HTTPS origins used by the site |

Database name, user, host, and port can also be supplied with the variables
listed above. Production mode requires a Django key, database password, and
allowed host names. HTTPS redirects and secure session/CSRF cookies default to
enabled in production. Configure proxy SSL trust only when the hosting proxy
is controlled and forwards the HTTPS protocol correctly.

HSTS is intentionally disabled until the production domain and HTTPS behavior
have been confirmed. Enable it only after HTTPS is reliably enforced; HSTS
settings can affect visitors for the configured duration. Before public
deployment, rotate any credentials that were previously stored in source,
configure the production secrets, and run:

```powershell
python manage.py check --deploy
```

Do not publish `.venv`, local environment files, database backups, or secrets
to GitHub.
