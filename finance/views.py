import csv
from collections import defaultdict
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.http import require_GET, require_POST

from academics.models import AcademicSemester, Programme
from students.models import Student
from notifications.models import Notification
from notifications.services import notify_user

from .forms import FeeScheduleForm, StudentPaymentForm, StudentRefundForm
from .models import (
    MpesaOnlinePayment,
    StudentInvoice,
    StudentPayment,
    StudentRefund,
)
from .services import (
    get_invoice_balance,
    record_student_payment,
    record_student_refund,
)


def _require_finance_access(user):
    if not user.is_active or (
        user.role not in {"FINANCE", "ADMIN"} and not user.is_superuser
    ):
        raise PermissionDenied(
            "Only finance officers and administrators can access this page."
        )


def _account_context(student, *, finance_access):
    invoices = StudentInvoice.objects.filter(
        student=student,
    ).select_related(
        "academic_semester",
        "fee_schedule",
    )
    invoice_balances = [
        {
            "invoice": invoice,
            "balance": get_invoice_balance(invoice),
        }
        for invoice in invoices
    ]
    payments = StudentPayment.objects.filter(
        student=student,
    ).prefetch_related("refunds")

    return {
        "student": student,
        "invoice_balances": invoice_balances,
        "payments": payments,
        "finance_access": finance_access,
        "payment_form": StudentPaymentForm() if finance_access else None,
    }


@login_required
@require_GET
def dashboard(request):
    _require_finance_access(request.user)
    student = None
    admission_number = request.GET.get("admission_number", "").strip()
    if admission_number:
        student = Student.objects.select_related(
            "programme",
            "user",
        ).filter(
            admission_number__iexact=admission_number,
        ).first()
        if student is None:
            messages.info(
                request,
                "No student was found with that admission number.",
            )

    context = {
        "admission_number": admission_number,
        "fee_schedule_form": FeeScheduleForm(),
        "finance_access": True,
    }
    if student is not None:
        context.update(_account_context(student, finance_access=True))
    return render(request, "finance/account.html", context)


@login_required
@require_GET
def student_account(request):
    if not request.user.is_active or request.user.role != "STUDENT":
        raise PermissionDenied(
            "Only student accounts can view a student finance statement."
        )
    student = get_object_or_404(
        Student.objects.select_related("programme", "user"),
        user=request.user,
    )
    context = _account_context(student, finance_access=False)
    return render(request, "finance/account.html", context)


@login_required
@require_POST
def record_payment(request, student_id):
    _require_finance_access(request.user)
    student = get_object_or_404(Student, pk=student_id)
    form = StudentPaymentForm(request.POST)
    if form.is_valid():
        try:
            record_student_payment(
                student=student,
                amount=form.cleaned_data["amount"],
                reference=form.cleaned_data["reference"],
                method=form.cleaned_data["method"],
                recorded_by=request.user,
            )
        except ValidationError as error:
            for message in error.messages:
                messages.error(request, message)
        except IntegrityError:
            messages.error(
                request,
                "That payment reference has already been recorded.",
            )
        else:
            notify_user(
                recipient=student.user,
                event_type=Notification.EventType.FINANCE,
                title="Payment recorded",
                message=(
                    f"A payment of KES "
                    f"{form.cleaned_data['amount']:,.2f} was recorded "
                    "on your account."
                ),
                target_url=reverse("finance:student_account"),
            )
            messages.success(request, "Payment recorded successfully.")
            return redirect(
                "finance:student_detail",
                student_id=student.pk,
            )
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)

    query = urlencode({"admission_number": student.admission_number})
    return redirect(f"{reverse('finance:dashboard')}?{query}")


@login_required
@require_POST
def process_refund(request, payment_id):
    _require_finance_access(request.user)
    payment = get_object_or_404(
        StudentPayment.objects.select_related("student"),
        pk=payment_id,
    )
    form = StudentRefundForm(request.POST)
    if form.is_valid():
        try:
            record_student_refund(
                payment_id=payment.pk,
                amount=form.cleaned_data["amount"],
                reference=form.cleaned_data["reference"],
                processed_by=request.user,
            )
        except ValidationError as error:
            for message in error.messages:
                messages.error(request, message)
        except IntegrityError:
            messages.error(
                request,
                "That refund reference has already been recorded.",
            )
        else:
            notify_user(
                recipient=payment.student.user,
                event_type=Notification.EventType.FINANCE,
                title="Refund processed",
                message=(
                    f"A refund of KES "
                    f"{form.cleaned_data['amount']:,.2f} was processed "
                    "on your account."
                ),
                target_url=reverse("finance:student_account"),
            )
            messages.success(request, "Refund processed successfully.")
            return redirect(
                "finance:student_detail",
                student_id=payment.student_id,
            )
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)

    return redirect(
        "finance:student_detail",
        student_id=payment.student_id,
    )


@login_required
@require_POST
def create_fee_schedule(request):
    _require_finance_access(request.user)
    form = FeeScheduleForm(request.POST)
    if form.is_valid():
        schedule = form.save(commit=False)
        schedule.created_by = request.user
        try:
            with transaction.atomic():
                schedule.full_clean()
                schedule.save()
        except ValidationError as error:
            for message in error.messages:
                form.add_error(None, message)
        except IntegrityError:
            form.add_error(
                None,
                "A fee schedule already exists for that programme, "
                "semester, and study year.",
            )
        else:
            messages.success(request, "Fee schedule created successfully.")
            return redirect("finance:dashboard")

    for errors in form.errors.values():
        for error in errors:
            messages.error(request, error)
    return redirect("finance:dashboard")


@login_required
@require_GET
def student_detail(request, student_id):
    _require_finance_access(request.user)
    student = get_object_or_404(
        Student.objects.select_related("programme", "user"),
        pk=student_id,
    )
    context = _account_context(student, finance_access=True)
    context["fee_schedule_form"] = FeeScheduleForm()
    context["admission_number"] = student.admission_number
    return render(request, "finance/account.html", context)


def _finance_csv_cell(value):
    if isinstance(value, str) and value.lstrip(" \t\r\n").startswith(
        ("=", "+", "-", "@")
    ):
        return f"'{value}"
    return value


@login_required
@require_GET
def semester_report(request):
    user = request.user
    if not user.is_active or (
        user.role not in {"FINANCE", "ADMIN"} and not user.is_superuser
    ):
        raise PermissionDenied(
            "Only active finance staff and administrators can view this report."
        )

    semesters = AcademicSemester.objects.order_by("-start_date")
    current_semester = semesters.filter(is_current=True).first()
    semester_id_raw = request.GET.get("semester", "").strip()
    semester_id = semester_id_raw or (
        str(current_semester.pk) if current_semester else ""
    )
    selected_semester = None
    filter_errors = []
    if semester_id:
        try:
            semester_id_value = int(semester_id)
        except ValueError:
            filter_errors.append("Choose a valid academic semester.")
        else:
            selected_semester = semesters.filter(
                pk=semester_id_value,
            ).first()
            if selected_semester is None:
                filter_errors.append("Choose a valid academic semester.")

    programme_id_raw = request.GET.get("programme", "").strip()
    study_year_raw = request.GET.get("study_year", "").strip()
    programme_id = None
    if programme_id_raw:
        try:
            programme_id = int(programme_id_raw)
        except ValueError:
            filter_errors.append("Choose a valid programme.")
        else:
            if not Programme.objects.filter(pk=programme_id).exists():
                filter_errors.append("Choose a valid programme.")

    study_year = None
    if study_year_raw:
        try:
            study_year = int(study_year_raw)
        except ValueError:
            filter_errors.append("Study year must be a positive number.")
        else:
            if study_year < 1:
                filter_errors.append("Study year must be a positive number.")

    invoice_rows = []
    payment_summaries = []
    refund_summaries = []
    invoice_page = None
    totals = {
        "invoice_count": 0,
        "amount_due": Decimal("0.00"),
        "amount_paid": Decimal("0.00"),
        "outstanding": Decimal("0.00"),
        "account_credit": Decimal("0.00"),
        "payments": Decimal("0.00"),
        "refunds": Decimal("0.00"),
    }

    report_ready = selected_semester is not None
    if report_ready and not filter_errors:
        invoice_query = StudentInvoice.objects.filter(
            academic_semester=selected_semester,
        )
        if programme_id:
            invoice_query = invoice_query.filter(
                fee_schedule__programme_id=programme_id,
            )
        if study_year:
            invoice_query = invoice_query.filter(study_year=study_year)
        invoices = list(
            invoice_query.select_related(
                "academic_semester",
                "fee_schedule__programme",
                "student",
            ).order_by(
                "student_id",
                "academic_semester__start_date",
                "pk",
            )
        )

        student_ids = {invoice.student_id for invoice in invoices}
        payments_by_student = dict(
            StudentPayment.objects.filter(
                student_id__in=student_ids,
            ).values("student_id").annotate(
                total=Sum("amount"),
            ).values_list("student_id", "total")
        )
        refunds_by_student = dict(
            StudentRefund.objects.filter(
                payment__student_id__in=student_ids,
            ).values("payment__student_id").annotate(
                total=Sum("amount"),
            ).values_list("payment__student_id", "total")
        )

        all_invoices = StudentInvoice.objects.filter(
            student_id__in=student_ids,
        ).order_by(
            "student_id",
            "academic_semester__start_date",
            "pk",
        ).values(
            "pk",
            "student_id",
            "amount_due",
        )
        prior_due_by_invoice = {}
        all_due_by_student = defaultdict(lambda: Decimal("0.00"))
        for invoice in all_invoices:
            student_id = invoice["student_id"]
            prior_due_by_invoice[invoice["pk"]] = (
                all_due_by_student[student_id]
            )
            all_due_by_student[student_id] += invoice["amount_due"]

        credit_by_student = {}
        for invoice in invoices:
            student_id = invoice.student_id
            net_account_payments = (
                payments_by_student.get(student_id, Decimal("0.00"))
                - refunds_by_student.get(student_id, Decimal("0.00"))
            )
            available_for_invoice = max(
                net_account_payments
                - prior_due_by_invoice.get(
                    invoice.pk,
                    Decimal("0.00"),
                ),
                Decimal("0.00"),
            )
            amount_paid = min(available_for_invoice, invoice.amount_due)
            outstanding = max(
                invoice.amount_due - amount_paid,
                Decimal("0.00"),
            )
            account_credit = max(
                net_account_payments
                - all_due_by_student[student_id],
                Decimal("0.00"),
            )
            credit_by_student[student_id] = account_credit
            invoice_rows.append(
                {
                    "invoice": invoice,
                    "amount_paid": amount_paid,
                    "outstanding": outstanding,
                }
            )

        totals["invoice_count"] = len(invoice_rows)
        totals["amount_due"] = sum(
            (row["invoice"].amount_due for row in invoice_rows),
            Decimal("0.00"),
        )
        totals["amount_paid"] = sum(
            (row["amount_paid"] for row in invoice_rows),
            Decimal("0.00"),
        )
        totals["outstanding"] = sum(
            (row["outstanding"] for row in invoice_rows),
            Decimal("0.00"),
        )
        totals["account_credit"] = sum(
            credit_by_student.values(),
            Decimal("0.00"),
        )

        payment_period = StudentPayment.objects.filter(
            student_id__in=student_ids,
            paid_at__date__range=(
                selected_semester.start_date,
                selected_semester.end_date,
            ),
        )
        refund_period = StudentRefund.objects.filter(
            payment__student_id__in=student_ids,
            processed_at__date__range=(
                selected_semester.start_date,
                selected_semester.end_date,
            ),
        )
        payment_summaries = list(
            payment_period.values("method").annotate(
                count=Count("pk"),
                total=Sum("amount"),
            ).order_by("method")
        )
        refund_summaries = list(
            refund_period.values("payment__method").annotate(
                count=Count("pk"),
                total=Sum("amount"),
            ).order_by("payment__method")
        )
        payment_method_labels = dict(StudentPayment.Method.choices)
        for row in payment_summaries:
            row["method_label"] = payment_method_labels.get(
                row["method"],
                row["method"],
            )
        for row in refund_summaries:
            row["method_label"] = payment_method_labels.get(
                row["payment__method"],
                row["payment__method"],
            )
        totals["payments"] = sum(
            (row["total"] for row in payment_summaries),
            Decimal("0.00"),
        )
        totals["refunds"] = sum(
            (row["total"] for row in refund_summaries),
            Decimal("0.00"),
        )

        report_format = request.GET.get("format", "")
        if report_format == "csv":
            response = HttpResponse(content_type="text/csv; charset=utf-8")
            response["Content-Disposition"] = (
                f'attachment; filename="finance_{selected_semester.pk}_report.csv"'
            )
            writer = csv.writer(response)
            writer.writerow(
                ["Academic semester", _finance_csv_cell(str(selected_semester))]
            )
            writer.writerow(
                [
                    "Current invoice balance basis",
                    "All student-account payments and refunds; "
                    "oldest-invoice-first allocation",
                ]
            )
            writer.writerow(
                [
                    "Transaction date window",
                    selected_semester.start_date.isoformat(),
                    selected_semester.end_date.isoformat(),
                ]
            )
            writer.writerow([])
            writer.writerow(
                [
                    "Current invoice balances",
                    "Invoice count",
                    "Amount due",
                    "Allocated paid",
                    "Outstanding",
                    "Account credit",
                ]
            )
            writer.writerow(
                [
                    "",
                    totals["invoice_count"],
                    totals["amount_due"],
                    totals["amount_paid"],
                    totals["outstanding"],
                    totals["account_credit"],
                ]
            )
            writer.writerow(
                [
                    "Student admission number",
                    "Student name",
                    "Programme",
                    "Study year",
                    "Invoice number",
                    "Amount due",
                    "Current paid",
                    "Current outstanding",
                ]
            )
            for row in invoice_rows:
                invoice = row["invoice"]
                student = invoice.student
                writer.writerow(
                    [
                        _finance_csv_cell(student.admission_number),
                        _finance_csv_cell(
                            " ".join(
                                part
                                for part in (
                                    student.first_name,
                                    student.middle_name,
                                    student.last_name,
                                )
                                if part
                            )
                        ),
                        _finance_csv_cell(invoice.fee_schedule.programme.code),
                        invoice.study_year,
                        invoice.invoice_number,
                        invoice.amount_due,
                        row["amount_paid"],
                        row["outstanding"],
                    ]
                )
            writer.writerow([])
            writer.writerow(["Payment activity by method", "Count", "Total"])
            for row in payment_summaries:
                method_label = dict(StudentPayment.Method.choices).get(
                    row["method"],
                    row["method"],
                )
                writer.writerow(
                    [
                        _finance_csv_cell(method_label),
                        row["count"],
                        row["total"],
                    ]
                )
            writer.writerow([])
            writer.writerow(["Refund activity by method", "Count", "Total"])
            for row in refund_summaries:
                method_label = dict(StudentPayment.Method.choices).get(
                    row["payment__method"],
                    row["payment__method"],
                )
                writer.writerow(
                    [
                        _finance_csv_cell(method_label),
                        row["count"],
                        row["total"],
                    ]
                )
            writer.writerow([])
            writer.writerow(
                [
                    "Payment date",
                    "Payment reference",
                    "Student admission number",
                    "Method",
                    "Amount",
                ]
            )
            for payment in payment_period.select_related(
                "student",
            ).order_by("paid_at", "pk").iterator(chunk_size=1000):
                writer.writerow(
                    [
                        payment.paid_at.isoformat(),
                        _finance_csv_cell(payment.reference),
                        _finance_csv_cell(payment.student.admission_number),
                        payment.get_method_display(),
                        payment.amount,
                    ]
                )
            writer.writerow([])
            writer.writerow(
                [
                    "Refund date",
                    "Refund reference",
                    "Original payment reference",
                    "Student admission number",
                    "Method",
                    "Amount",
                ]
            )
            for refund in refund_period.select_related(
                "payment__student",
            ).order_by("processed_at", "pk").iterator(chunk_size=1000):
                writer.writerow(
                    [
                        refund.processed_at.isoformat(),
                        _finance_csv_cell(refund.reference),
                        _finance_csv_cell(refund.payment.reference),
                        _finance_csv_cell(
                            refund.payment.student.admission_number
                        ),
                        refund.payment.get_method_display(),
                        refund.amount,
                    ]
                )
            return response

        invoice_page = Paginator(invoice_rows, 50).get_page(
            request.GET.get("page")
        )

    export_filters = request.GET.copy()
    export_filters.pop("format", None)
    export_filters.pop("page", None)
    if selected_semester:
        export_filters["semester"] = str(selected_semester.pk)
    export_filters["format"] = "csv"
    context = {
        "semesters": semesters,
        "selected_semester": selected_semester,
        "programmes": Programme.objects.order_by("code"),
        "programme_id": programme_id_raw,
        "study_year": study_year_raw,
        "filter_errors": filter_errors,
        "report_ready": report_ready,
        "totals": totals,
        "invoice_page": invoice_page,
        "payment_summaries": payment_summaries,
        "refund_summaries": refund_summaries,
        "transaction_start_date": (
            selected_semester.start_date if selected_semester else None
        ),
        "transaction_end_date": (
            selected_semester.end_date if selected_semester else None
        ),
        "csv_query": export_filters.urlencode(),
        "previous_page_query": None,
        "next_page_query": None,
    }
    if invoice_page is not None:
        page_filters = request.GET.copy()
        page_filters.pop("format", None)
        if invoice_page.has_previous():
            previous_filters = page_filters.copy()
            previous_filters["page"] = invoice_page.previous_page_number()
            context["previous_page_query"] = previous_filters.urlencode()
        if invoice_page.has_next():
            next_filters = page_filters.copy()
            next_filters["page"] = invoice_page.next_page_number()
            context["next_page_query"] = next_filters.urlencode()
    return render(
        request,
        "finance/semester_report.html",
        context,
        status=400 if filter_errors else 200,
    )


@login_required
@require_GET
def payment_receipt(request, payment_id):
    payment = get_object_or_404(
        StudentPayment.objects.select_related(
            "student",
            "student__programme",
            "student__programme__department",
            "mpesa_online_payment",
        ),
        pk=payment_id,
    )

    if request.user.role == "STUDENT" and payment.student.user_id != request.user.id:
        raise PermissionDenied("You can only access receipts for your own payments.")
    elif (
        request.user.role not in {"STUDENT", "FINANCE", "ADMIN"}
        and not request.user.is_superuser
    ):
        raise PermissionDenied("Unauthorized to view financial receipts.")

    invoices = StudentInvoice.objects.filter(
        student=payment.student,
    ).select_related("academic_semester")
    invoice_balances = [
        {
            "invoice": inv,
            "balance": get_invoice_balance(inv),
        }
        for inv in invoices
    ]
    total_invoiced = sum(
        (b["invoice"].amount_due for b in invoice_balances),
        Decimal("0.00"),
    )
    total_paid = sum(
        (b["balance"].amount_paid for b in invoice_balances),
        Decimal("0.00"),
    )
    total_balance = max(total_invoiced - total_paid, Decimal("0.00"))

    context = {
        "payment": payment,
        "student": payment.student,
        "total_invoiced": total_invoiced,
        "total_paid": total_paid,
        "total_balance": total_balance,
        "mpesa_payment": getattr(payment, "mpesa_online_payment", None),
    }
    return render(request, "finance/payment_receipt.html", context)


@login_required
@require_GET
def mpesa_reconciliation(request):
    _require_finance_access(request.user)

    transactions = MpesaOnlinePayment.objects.select_related(
        "student", "student_payment", "invoice"
    ).order_by("-initiated_at")

    status_filter = request.GET.get("status", "").strip().upper()
    if status_filter:
        transactions = transactions.filter(status=status_filter)

    search = request.GET.get("search", "").strip()
    if search:
        transactions = transactions.filter(
            Q(mpesa_receipt_number__icontains=search)
            | Q(checkout_request_id__icontains=search)
            | Q(phone_number__icontains=search)
            | Q(student__admission_number__icontains=search)
        )

    total_count = transactions.count()
    success_count = transactions.filter(
        status=MpesaOnlinePayment.Status.SUCCESS,
    ).count()
    pending_count = transactions.filter(
        status=MpesaOnlinePayment.Status.PENDING,
    ).count()
    failed_count = transactions.filter(
        status__in=[
            MpesaOnlinePayment.Status.FAILED,
            MpesaOnlinePayment.Status.CANCELLED,
            MpesaOnlinePayment.Status.TIMEOUT,
        ],
    ).count()

    total_amount_collected = (
        transactions.filter(
            status=MpesaOnlinePayment.Status.SUCCESS,
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )

    paginator = Paginator(transactions, 30)
    page_obj = paginator.get_page(request.GET.get("page"))

    context = {
        "transactions": page_obj,
        "status_filter": status_filter,
        "search": search,
        "total_count": total_count,
        "success_count": success_count,
        "pending_count": pending_count,
        "failed_count": failed_count,
        "total_amount_collected": total_amount_collected,
        "statuses": MpesaOnlinePayment.Status.choices,
    }
    return render(request, "finance/mpesa_reconciliation.html", context)
