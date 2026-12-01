from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_CEILING
import logging
from typing import Any, Dict, Optional, Tuple

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from academics.models import AcademicSemester
from students.models import Student

from .models import (
    FeeSchedule,
    MpesaOnlinePayment,
    StudentInvoice,
    StudentPayment,
    StudentRefund,
)
from . import daraja

logger = logging.getLogger(__name__)

MINIMUM_FEE_PERCENTAGE = Decimal("0.60")


class MissingFeeSchedule(Exception):
    pass


@dataclass(frozen=True)
class InvoiceBalance:
    invoice: StudentInvoice
    amount_paid: Decimal
    amount_due: Decimal
    minimum_required: Decimal
    credit_balance: Decimal
    can_register: bool


def _net_account_payments(student):
    total_payments = student.payments.aggregate(
        total=Sum("amount"),
    )["total"] or Decimal("0.00")
    total_refunds = StudentRefund.objects.filter(
        payment__student=student,
    ).aggregate(
        total=Sum("amount"),
    )["total"] or Decimal("0.00")
    return total_payments - total_refunds


def issue_student_invoice(student, academic_semester, issued_by):
    if not isinstance(academic_semester, AcademicSemester):
        raise TypeError("academic_semester must be an AcademicSemester.")

    with transaction.atomic():
        Student.objects.select_for_update().get(pk=student.pk)
        existing_invoice = (
            StudentInvoice.objects.select_for_update()
            .filter(
                student=student,
                academic_semester=academic_semester,
            )
            .first()
        )
        if existing_invoice:
            return existing_invoice

        try:
            fee_schedule = FeeSchedule.objects.select_for_update().get(
                programme=student.programme,
                academic_semester=academic_semester,
                study_year=student.current_year_of_study,
            )
        except FeeSchedule.DoesNotExist as error:
            raise MissingFeeSchedule(
                "No semester fee schedule is configured for your programme "
                "and year of study. Please contact Finance."
            ) from error

        invoice = StudentInvoice(
            student=student,
            fee_schedule=fee_schedule,
            academic_semester=academic_semester,
            study_year=student.current_year_of_study,
            amount_due=fee_schedule.amount,
            issued_by=issued_by,
        )
        invoice.full_clean()
        invoice.save()
        return invoice


def get_invoice_balance(invoice):
    if not invoice.pk:
        raise ValueError("A saved invoice is required.")

    net_payments = _net_account_payments(invoice.student)
    prior_invoices = StudentInvoice.objects.filter(
        student=invoice.student,
    ).filter(
        Q(academic_semester__start_date__lt=invoice.academic_semester.start_date)
        | Q(
            academic_semester__start_date=invoice.academic_semester.start_date,
            pk__lt=invoice.pk,
        )
    ).aggregate(
        total=Sum("amount_due"),
    )["total"] or Decimal("0.00")
    all_invoices = StudentInvoice.objects.filter(
        student=invoice.student,
    ).aggregate(
        total=Sum("amount_due"),
    )["total"] or Decimal("0.00")

    available_for_invoice = max(
        net_payments - prior_invoices,
        Decimal("0.00"),
    )
    amount_paid = min(available_for_invoice, invoice.amount_due)
    minimum_required = (
        invoice.amount_due * MINIMUM_FEE_PERCENTAGE
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_CEILING,
    )
    credit_balance = max(
        net_payments - all_invoices,
        Decimal("0.00"),
    )

    return InvoiceBalance(
        invoice=invoice,
        amount_paid=amount_paid,
        amount_due=max(invoice.amount_due - amount_paid, Decimal("0.00")),
        minimum_required=minimum_required,
        credit_balance=credit_balance,
        can_register=amount_paid >= minimum_required,
    )


def get_registration_fee_status(student, academic_semester):
    invoice = StudentInvoice.objects.filter(
        student=student,
        academic_semester=academic_semester,
    ).first()
    if invoice is None:
        return None
    return get_invoice_balance(invoice)


def record_student_payment(
    *,
    student,
    amount,
    reference,
    method,
    recorded_by,
    paid_at=None,
):
    with transaction.atomic():
        Student.objects.select_for_update().get(pk=student.pk)
        payment = StudentPayment(
            student=student,
            amount=amount,
            reference=reference,
            method=method,
            recorded_by=recorded_by,
        )
        if paid_at is not None:
            payment.paid_at = paid_at
        payment.full_clean()
        payment.save()
        return payment


def record_student_refund(
    *,
    payment_id,
    amount,
    reference,
    processed_by,
    processed_at=None,
):
    with transaction.atomic():
        payment_snapshot = StudentPayment.objects.only(
            "student_id",
        ).get(pk=payment_id)
        Student.objects.select_for_update().get(
            pk=payment_snapshot.student_id,
        )
        payment = StudentPayment.objects.select_for_update().get(
            pk=payment_id,
        )
        refund = StudentRefund(
            payment=payment,
            amount=amount,
            reference=reference,
            processed_by=processed_by,
        )
        if processed_at is not None:
            refund.processed_at = processed_at
        refund.full_clean()
        refund.save()
        return refund


# ==============================================================================
# Safaricom Daraja Lipa Na M-Pesa Online (STK Push) Services
# ==============================================================================

def initiate_student_mpesa_payment(
    *,
    student: Student,
    phone_number: str,
    amount: Decimal,
    payment_type: str = MpesaOnlinePayment.PaymentType.TUITION,
    invoice: Optional[StudentInvoice] = None,
    academic_semester: Optional[AcademicSemester] = None,
    bed_allocation: Optional[Any] = None,
) -> MpesaOnlinePayment:
    """
    Validates, records, and dispatches a Lipa Na M-Pesa STK Push request for a student.
    """
    if student.status != Student.Status.ACTIVE:
        raise ValidationError("Inactive students cannot initiate payment requests.")

    normalized_phone = daraja.normalize_phone_number(phone_number)
    dec_amount = Decimal(str(amount)).quantize(Decimal("0.01"))
    if dec_amount <= Decimal("0.00"):
        raise ValidationError("Payment amount must be greater than zero.")

    # Determine semester from invoice or bed_allocation if not passed
    semester = academic_semester
    if not semester and invoice:
        semester = invoice.academic_semester
    elif not semester and bed_allocation:
        semester = bed_allocation.academic_semester
    if not semester:
        semester = AcademicSemester.objects.filter(is_current=True).first()

    account_ref = student.admission_number
    desc = "Tuition Fee" if payment_type == MpesaOnlinePayment.PaymentType.TUITION else "Hostel Fee"

    with transaction.atomic():
        payment_record = MpesaOnlinePayment(
            student=student,
            payment_type=payment_type,
            invoice=invoice,
            academic_semester=semester,
            bed_allocation=bed_allocation,
            phone_number=normalized_phone,
            amount=dec_amount,
            account_reference=account_ref,
            transaction_desc=desc,
            status=MpesaOnlinePayment.Status.PENDING,
        )
        payment_record.full_clean()
        payment_record.save()

    # Initiate API request with Safaricom Daraja
    try:
        daraja_response = daraja.initiate_stk_push(
            phone_number=normalized_phone,
            amount=dec_amount,
            account_reference=account_ref,
            transaction_desc=desc,
        )
    except Exception as error:
        payment_record.status = MpesaOnlinePayment.Status.FAILED
        payment_record.result_desc = str(error)[:500]
        payment_record.save(update_fields=["status", "result_desc", "updated_at"])
        raise

    # Store MerchantRequestID & CheckoutRequestID
    payment_record.merchant_request_id = daraja_response.get("MerchantRequestID", "")
    payment_record.checkout_request_id = daraja_response.get("CheckoutRequestID", "")
    payment_record.result_desc = daraja_response.get("ResponseDescription", "")
    payment_record.save(
        update_fields=["merchant_request_id", "checkout_request_id", "result_desc", "updated_at"]
    )

    return payment_record


def process_mpesa_stk_callback(payload: Dict[str, Any]) -> Tuple[bool, str, Optional[MpesaOnlinePayment]]:
    """
    Securely and idempotently processes Safaricom Daraja STK Push callbacks.
    Guarantees:
      - Only result_code == 0 settles payments.
      - Uses row-level lock (select_for_update) to prevent concurrent double-settlements.
      - Idempotent: Repeated callbacks do not duplicate StudentPayment or settled balances.
      - Never allows pending/failed/cancelled states to settle an invoice.
    """
    body = payload.get("Body", {})
    stk_callback = body.get("stkCallback", {})

    merchant_request_id = stk_callback.get("MerchantRequestID", "")
    checkout_request_id = stk_callback.get("CheckoutRequestID", "")
    result_code = stk_callback.get("ResultCode")
    result_desc = stk_callback.get("ResultDesc", "")

    if not checkout_request_id:
        logger.error("M-Pesa STK callback missing CheckoutRequestID: %s", payload)
        return False, "Missing CheckoutRequestID", None

    with transaction.atomic():
        try:
            payment = (
                MpesaOnlinePayment.objects.select_for_update()
                .get(checkout_request_id=checkout_request_id)
            )
        except MpesaOnlinePayment.DoesNotExist:
            logger.warning(
                "M-Pesa callback received for unknown CheckoutRequestID: %s",
                checkout_request_id,
            )
            return False, "Transaction not found", None

        # Idempotency Check: If already processed successfully, safely acknowledge
        if payment.status == MpesaOnlinePayment.Status.SUCCESS:
            logger.info(
                "M-Pesa callback for %s already settled. Idempotent return.",
                checkout_request_id,
            )
            return True, "Already settled", payment

        payment.raw_callback_payload = payload
        payment.result_code = result_code
        payment.result_desc = result_desc[:500]

        # 1. SUCCESS (ResultCode 0)
        if result_code == 0:
            metadata_items = (
                stk_callback.get("CallbackMetadata", {}).get("Item", [])
            )
            meta_dict = {}
            for item in metadata_items:
                name = item.get("Name")
                if name:
                    meta_dict[name] = item.get("Value")

            receipt_number = meta_dict.get("MpesaReceiptNumber")
            callback_amount = meta_dict.get("Amount")
            trans_date_raw = meta_dict.get("TransactionDate")

            if not receipt_number:
                logger.error("Callback succeeded but MpesaReceiptNumber is missing.")
                payment.status = MpesaOnlinePayment.Status.FAILED
                payment.result_desc = "Missing M-Pesa receipt number in callback."
                payment.save()
                return False, "Missing receipt number", payment

            if callback_amount is None:
                logger.error("Callback succeeded but Amount is missing.")
                payment.status = MpesaOnlinePayment.Status.FAILED
                payment.result_desc = "Missing M-Pesa callback amount."
                payment.save()
                return False, "Missing callback amount", payment

            try:
                recorded_amount = Decimal(str(callback_amount)).quantize(
                    Decimal("0.01")
                )
            except (InvalidOperation, ValueError):
                logger.error(
                    "Callback succeeded but Amount is invalid: %r",
                    callback_amount,
                )
                payment.status = MpesaOnlinePayment.Status.FAILED
                payment.result_desc = "Invalid M-Pesa callback amount."
                payment.save()
                return False, "Invalid callback amount", payment

            if recorded_amount != payment.amount:
                logger.error(
                    "M-Pesa callback amount mismatch: checkout=%s expected=%s received=%s",
                    checkout_request_id,
                    payment.amount,
                    recorded_amount,
                )
                payment.status = MpesaOnlinePayment.Status.FAILED
                payment.result_desc = (
                    f"Callback amount KES {recorded_amount} does not match "
                    f"initiated amount KES {payment.amount}."
                )[:500]
                payment.save()
                return False, "Callback amount mismatch", payment

            # Parse payment timestamp (Format: YYYYMMDDHHmmss)
            paid_at = timezone.now()
            if trans_date_raw:
                try:
                    parsed_dt = datetime.strptime(str(trans_date_raw), "%Y%m%d%H%M%S")
                    paid_at = timezone.make_aware(parsed_dt, timezone.get_current_timezone())
                except Exception:
                    paid_at = timezone.now()

            # Record official student payment into existing financial ledger
            system_user = payment.student.user

            student_payment = record_student_payment(
                student=payment.student,
                amount=recorded_amount,
                reference=str(receipt_number),
                method=StudentPayment.Method.MPESA,
                recorded_by=system_user,
                paid_at=paid_at,
            )

            payment.student_payment = student_payment
            payment.mpesa_receipt_number = str(receipt_number)
            payment.status = MpesaOnlinePayment.Status.SUCCESS
            payment.completed_at = timezone.now()
            payment.save()

            logger.info(
                "M-Pesa payment %s verified successfully. Student: %s, Amount: KES %s",
                receipt_number,
                payment.student.admission_number,
                recorded_amount,
            )
            return True, "Payment settled successfully", payment

        # 2. USER CANCELLED (ResultCode 1032)
        elif result_code == 1032:
            payment.status = MpesaOnlinePayment.Status.CANCELLED
            payment.completed_at = timezone.now()
            payment.save()
            logger.info("M-Pesa payment %s cancelled by user.", checkout_request_id)
            return True, "Payment cancelled by user", payment

        # 3. TIMEOUT (ResultCode 1037)
        elif result_code == 1037:
            payment.status = MpesaOnlinePayment.Status.TIMEOUT
            payment.completed_at = timezone.now()
            payment.save()
            logger.info("M-Pesa payment %s timed out.", checkout_request_id)
            return True, "Payment timed out", payment

        # 4. OTHER FAILURES
        else:
            payment.status = MpesaOnlinePayment.Status.FAILED
            payment.completed_at = timezone.now()
            payment.save()
            logger.warning(
                "M-Pesa payment %s failed with code %s: %s",
                checkout_request_id,
                result_code,
                result_desc,
            )
            return True, f"Payment failed: {result_desc}", payment
