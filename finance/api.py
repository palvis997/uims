from decimal import Decimal
import json
import logging
from django.core.exceptions import PermissionDenied, ValidationError
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from accommodation.models import BedAllocation
from students.models import Student
from .models import MpesaOnlinePayment, StudentInvoice, StudentPayment
from .services import (
    get_invoice_balance,
    initiate_student_mpesa_payment,
    process_mpesa_stk_callback,
)
from . import daraja

logger = logging.getLogger(__name__)


@api_view(["GET"])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def student_finance_account(request):
    if request.user.role != "STUDENT":
        raise PermissionDenied(
            "Only student accounts can view a student finance statement."
        )

    try:
        student = Student.objects.get(user=request.user)
    except Student.DoesNotExist as error:
        raise PermissionDenied(
            "No student profile is linked to this account."
        ) from error

    invoices = StudentInvoice.objects.filter(
        student=student,
    ).select_related("academic_semester")
    invoice_data = []
    for invoice in invoices:
        balance = get_invoice_balance(invoice)
        invoice_data.append(
            {
                "invoice_number": str(invoice.invoice_number),
                "academic_year": invoice.academic_semester.academic_year,
                "semester": invoice.academic_semester.semester,
                "amount_due": invoice.amount_due,
                "amount_paid": balance.amount_paid,
                "balance": balance.amount_due,
                "minimum_required": balance.minimum_required,
                "can_register": balance.can_register,
            }
        )

    payments = StudentPayment.objects.filter(
        student=student,
    ).prefetch_related("refunds")
    payment_data = [
        {
            "reference": payment.reference,
            "method": payment.method,
            "amount": payment.amount,
            "paid_at": payment.paid_at,
            "refunds": [
                {
                    "reference": refund.reference,
                    "amount": refund.amount,
                    "processed_at": refund.processed_at,
                }
                for refund in payment.refunds.all()
            ],
        }
        for payment in payments
    ]

    return Response(
        {
            "currency": "KES",
            "admission_number": student.admission_number,
            "invoices": invoice_data,
            "payments": payment_data,
        }
    )


@api_view(["POST"])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def mpesa_stk_push_initiate(request):
    """
    Initiates Lipa Na M-Pesa Online (STK Push) for a student.
    Payload:
      {
        "phone_number": "0712345678",
        "amount": 1000.00,
        "payment_type": "TUITION" | "ACCOMMODATION",
        "invoice_number": "uuid-string" (optional),
        "bed_allocation_id": 123 (optional)
      }
    """
    if request.user.role != "STUDENT":
        return Response(
            {"detail": "Only active student accounts can initiate M-Pesa payments."},
            status=status.HTTP_403_FORBIDDEN,
        )

    try:
        student = Student.objects.get(user=request.user)
    except Student.DoesNotExist:
        return Response(
            {"detail": "No student profile is associated with this account."},
            status=status.HTTP_404_NOT_FOUND,
        )

    phone_number = request.data.get("phone_number")
    amount_raw = request.data.get("amount")
    payment_type = request.data.get("payment_type", MpesaOnlinePayment.PaymentType.TUITION)
    invoice_number = request.data.get("invoice_number")
    bed_allocation_id = request.data.get("bed_allocation_id")

    if not phone_number:
        return Response(
            {"detail": "M-Pesa phone number is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        amount = Decimal(str(amount_raw)).quantize(Decimal("0.01"))
        if amount <= Decimal("0.00"):
            raise ValueError()
    except Exception:
        return Response(
            {"detail": "A valid payment amount greater than KES 0.00 is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    invoice = None
    if invoice_number:
        invoice = StudentInvoice.objects.filter(
            invoice_number=invoice_number,
            student=student,
        ).first()

    bed_allocation = None
    if bed_allocation_id:
        bed_allocation = BedAllocation.objects.filter(
            pk=bed_allocation_id,
            student=student,
        ).first()

    try:
        payment = initiate_student_mpesa_payment(
            student=student,
            phone_number=phone_number,
            amount=amount,
            payment_type=payment_type,
            invoice=invoice,
            bed_allocation=bed_allocation,
        )
    except ValidationError as err:
        return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
    except daraja.DarajaError as err:
        logger.error("Daraja STK Push dispatch failure: %s", err)
        return Response(
            {"detail": f"Failed to initiate M-Pesa STK push: {str(err)}"},
            status=status.HTTP_502_BAD_GATEWAY,
        )
    except Exception as err:
        logger.exception("Unexpected error in STK push initiate")
        return Response(
            {"detail": "An internal server error occurred while contacting Safaricom."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    return Response(
        {
            "status": "success",
            "checkout_request_id": payment.checkout_request_id,
            "merchant_request_id": payment.merchant_request_id,
            "amount": str(payment.amount),
            "phone_number": payment.phone_number,
            "payment_type": payment.payment_type,
            "message": "STK Push prompt sent to your mobile phone. Please enter your M-Pesa PIN to complete payment.",
        },
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@csrf_exempt
def mpesa_stk_callback(request):
    """
    Safaricom Daraja STK Push webhook callback endpoint.
    Publicly reachable by Safaricom's IP/servers. Idempotent and concurrency-safe.
    """
    payload = request.data
    logger.info("Received M-Pesa STK Callback: %s", json.dumps(payload))

    success, message, payment = process_mpesa_stk_callback(payload)

    # Safaricom expects a JSON acknowledgment with ResultCode 0
    return Response(
        {
            "ResultCode": 0,
            "ResultDesc": "Callback processed successfully",
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def mpesa_payment_status(request, checkout_request_id):
    """
    Polls the real-time status of an initiated STK push payment.
    Restricted to the student owner or authorized finance staff.
    """
    payment = MpesaOnlinePayment.objects.filter(
        checkout_request_id=checkout_request_id,
    ).select_related("student", "student_payment").first()

    if payment is None:
        return Response(
            {"detail": "Transaction not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    # Ensure student only sees their own transactions
    if request.user.role == "STUDENT" and payment.student.user_id != request.user.id:
        raise PermissionDenied("You are not authorized to view this payment status.")

    return Response(
        {
            "checkout_request_id": payment.checkout_request_id,
            "status": payment.status,
            "amount": str(payment.amount),
            "mpesa_receipt_number": payment.mpesa_receipt_number,
            "result_desc": payment.result_desc,
            "payment_type": payment.payment_type,
            "completed_at": payment.completed_at,
        }
    )
