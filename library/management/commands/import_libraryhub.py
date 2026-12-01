import logging
import sqlite3
from collections import Counter
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from library.models import Book, BookCategory


logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = (
        "Audit the standalone LibraryHub database and optionally import "
        "book metadata. The source database is always read-only."
    )

    required_tables = {
        "catalog_book",
        "catalog_member",
        "catalog_borrowrecord",
        "catalog_reservation",
        "catalog_payment",
    }

    def add_arguments(self, parser):
        parser.add_argument(
            "--source",
            required=True,
            help="Path to the standalone LibraryHub SQLite database.",
        )
        parser.add_argument(
            "--commit",
            action="store_true",
            help=(
                "Import eligible book metadata into UIMS. Without this "
                "flag, the command only reports what it would import."
            ),
        )

    def handle(self, *args, **options):
        source = Path(options["source"]).expanduser().resolve()
        if not source.is_file():
            raise CommandError(f"Source database not found: {source}")

        try:
            data = self._read_source(source)
        except sqlite3.Error as error:
            logger.exception("Could not read LibraryHub database %s", source)
            raise CommandError(
                f"Could not read the source database: {error}"
            ) from error

        self._write_audit_report(data)
        plans = self._plan_book_imports(data["books"])
        self._write_book_plan(plans)

        if options["commit"]:
            imported = self._commit_books(plans)
            self.stdout.write(
                self.style.SUCCESS(
                    f"Imported {imported} book metadata record(s)."
                )
            )
        else:
            self.stdout.write(
                self.style.WARNING(
                    "Dry run only. No UIMS records were changed. "
                    "Use --commit to import eligible book metadata."
                )
            )

        self.stdout.write(
            "Legacy members, loans, reservations, and payments were not "
            "imported; they remain unchanged in the source database."
        )
        self.stdout.write(
            "No physical copies were created from legacy aggregate copy "
            "counts. Fine amounts and payment statuses were not converted."
        )

    def _read_source(self, source):
        connection = sqlite3.connect(
            f"{source.as_uri()}?mode=ro",
            uri=True,
        )
        connection.row_factory = sqlite3.Row
        try:
            tables = {
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
                )
            }
            missing = self.required_tables - tables
            if missing:
                raise CommandError(
                    "Source database is missing required tables: "
                    + ", ".join(sorted(missing))
                )

            counts = {
                table: connection.execute(
                    f'SELECT COUNT(*) FROM "{table}"'
                ).fetchone()[0]
                for table in sorted(self.required_tables)
            }
            borrow_statuses = self._status_counts(
                connection,
                "catalog_borrowrecord",
            )
            payment_statuses = self._status_counts(
                connection,
                "catalog_payment",
            )
            foreign_key_issues = {
                "borrow records": connection.execute(
                    "SELECT COUNT(*) FROM catalog_borrowrecord r "
                    "LEFT JOIN catalog_member m ON m.id = r.member_id "
                    "LEFT JOIN catalog_book b ON b.id = r.book_id "
                    "WHERE m.id IS NULL OR b.id IS NULL"
                ).fetchone()[0],
                "reservations": connection.execute(
                    "SELECT COUNT(*) FROM catalog_reservation r "
                    "LEFT JOIN catalog_member m ON m.id = r.member_id "
                    "LEFT JOIN catalog_book b ON b.id = r.book_id "
                    "WHERE m.id IS NULL OR b.id IS NULL"
                ).fetchone()[0],
                "payments": connection.execute(
                    "SELECT COUNT(*) FROM catalog_payment p "
                    "LEFT JOIN catalog_borrowrecord r "
                    "ON r.id = p.borrow_record_id "
                    "WHERE r.id IS NULL"
                ).fetchone()[0],
            }
            books = connection.execute(
                "SELECT id, title, author, isbn, genre, publisher, "
                "published_year, description "
                "FROM catalog_book ORDER BY id"
            ).fetchall()
            return {
                "counts": counts,
                "borrow_statuses": borrow_statuses,
                "payment_statuses": payment_statuses,
                "foreign_key_issues": foreign_key_issues,
                "books": books,
            }
        finally:
            connection.close()

    @staticmethod
    def _status_counts(connection, table):
        return connection.execute(
            f'SELECT status, COUNT(*) AS count FROM "{table}" '
            "GROUP BY status ORDER BY status"
        ).fetchall()

    def _write_audit_report(self, data):
        self.stdout.write("LibraryHub source record counts:")
        for table, count in data["counts"].items():
            self.stdout.write(f"  {table}: {count}")
        self.stdout.write("Legacy borrowing statuses:")
        for row in data["borrow_statuses"]:
            self.stdout.write(f"  {row['status']}: {row['count']}")
        self.stdout.write("Legacy payment statuses:")
        for row in data["payment_statuses"]:
            self.stdout.write(f"  {row['status']}: {row['count']}")
        self.stdout.write("Unmatched legacy foreign-key records:")
        for relation, count in data["foreign_key_issues"].items():
            self.stdout.write(f"  {relation}: {count}")

    def _plan_book_imports(self, source_books):
        existing_isbns = {
            isbn.strip().casefold()
            for isbn in Book.objects.exclude(isbn__isnull=True)
            .exclude(isbn="")
            .values_list("isbn", flat=True)
        }
        source_isbns = [
            row["isbn"].strip().casefold()
            for row in source_books
            if isinstance(row["isbn"], str) and row["isbn"].strip()
        ]
        duplicate_isbns = {
            isbn for isbn, count in Counter(source_isbns).items() if count > 1
        }

        plans = []
        for row in source_books:
            isbn_value = row["isbn"]
            isbn = isbn_value.strip() if isinstance(isbn_value, str) else ""
            normalized_isbn = isbn.casefold()
            reason = ""
            if not isinstance(isbn_value, str) or not normalized_isbn:
                reason = "missing ISBN; safe duplicate detection is unavailable"
            elif normalized_isbn in duplicate_isbns:
                reason = "duplicate ISBN in source database"
            elif normalized_isbn in existing_isbns:
                reason = "ISBN already exists in UIMS"
            elif (
                not isinstance(row["title"], str)
                or not row["title"].strip()
                or not isinstance(row["author"], str)
                or not row["author"].strip()
            ):
                reason = "title or author is empty"
            elif len(row["title"]) > 255 or len(row["author"]) > 255:
                reason = "title or author exceeds UIMS field length"
            elif len(isbn) > 20:
                reason = "ISBN exceeds UIMS field length"
            elif (
                row["publisher"] is not None
                and not isinstance(row["publisher"], str)
            ):
                reason = "publisher is not text"
            elif row["publisher"] and len(row["publisher"]) > 255:
                reason = "publisher exceeds UIMS field length"
            elif (
                row["published_year"] is not None
                and (
                    not isinstance(row["published_year"], int)
                    or not 0 <= row["published_year"] <= 32767
                )
            ):
                reason = "publication year is outside UIMS field range"
            elif (
                row["description"] is not None
                and not isinstance(row["description"], str)
            ):
                reason = "description is not text"

            plans.append({"source": row, "reason": reason})
        return plans

    def _write_book_plan(self, plans):
        eligible = sum(not plan["reason"] for plan in plans)
        self.stdout.write(
            f"Book metadata: {eligible} eligible, "
            f"{len(plans) - eligible} skipped."
        )
        for plan in plans:
            row = plan["source"]
            if plan["reason"]:
                self.stdout.write(
                    f"  Skipped source book {row['id']} "
                    f"(ISBN {row['isbn'] or 'missing'}): {plan['reason']}"
                )
            else:
                self.stdout.write(
                    f"  Eligible source book {row['id']} "
                    f"(ISBN {row['isbn']})"
                )

    @transaction.atomic
    def _commit_books(self, plans):
        imported = 0
        for plan in plans:
            if plan["reason"]:
                continue

            row = plan["source"]
            genre = row["genre"]
            category_name = (
                genre.strip()[:100] if isinstance(genre, str) else ""
            )
            if not category_name:
                category_name = "LibraryHub historical import"
            category, _ = BookCategory.objects.get_or_create(
                name=category_name,
            )
            Book.objects.create(
                title=row["title"].strip(),
                authors=row["author"].strip(),
                isbn=row["isbn"].strip(),
                category=category,
                publisher=(row["publisher"] or "").strip(),
                publication_year=row["published_year"],
                description=row["description"] or "",
            )
            imported += 1
        return imported
