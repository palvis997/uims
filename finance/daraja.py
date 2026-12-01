import base64
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, Optional, Tuple

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.utils import timezone

logger = logging.getLogger(__name__)


class DarajaError(Exception):
    """Base exception for Safaricom Daraja API errors."""
    def __init__(self, message: str, raw_response: Optional[Dict[str, Any]] = None, status_code: Optional[int] = None):
        super().__init__(message)
        self.raw_response = raw_response or {}
        self.status_code = status_code


class DarajaNetworkError(DarajaError):
    """Raised when network communication with Daraja fails."""
    pass


class DarajaAuthError(DarajaError):
    """Raised when OAuth 2.0 authentication fails."""
    pass


def normalize_phone_number(phone: str) -> str:
    """
    Normalizes a Kenyan mobile phone number to E.164 format without plus sign: 254XXXXXXXXX.
    Accepts:
      - 07XXXXXXXX or 01XXXXXXXX (10 digits)
      - 7XXXXXXXX or 1XXXXXXXX (9 digits)
      - 2547XXXXXXXX or 2541XXXXXXXX (12 digits)
      - +2547XXXXXXXX or +2541XXXXXXXX
    """
    if not phone:
        raise ValidationError("Phone number is required.")

    cleaned = re.sub(r"[\s\-\(\)\+]", "", str(phone))

    if cleaned.startswith("0") and len(cleaned) == 10:
        cleaned = "254" + cleaned[1:]
    elif cleaned.startswith("254") and len(cleaned) == 12:
        pass
    elif len(cleaned) == 9 and (cleaned.startswith("7") or cleaned.startswith("1")):
        cleaned = "254" + cleaned
    else:
        raise ValidationError(
            f"Invalid Kenyan phone number format: '{phone}'. "
            "Expected 10-digit number like 0712345678 or 12-digit number like 254712345678."
        )

    # Validate against known Kenyan mobile prefixes: 2547XX or 2541XX
    if not re.match(r"^254(7|1)\d{8}$", cleaned):
        raise ValidationError(
            f"Phone number '{phone}' is not a valid Safaricom/Kenyan mobile number."
        )

    return cleaned


def get_daraja_base_url() -> str:
    """Returns the base Daraja API URL based on settings."""
    env = getattr(settings, "DARAJA_ENVIRONMENT", "sandbox").strip().lower()
    if env == "production":
        return "https://api.safaricom.co.ke"
    return "https://sandbox.safaricom.co.ke"


def _http_request(url: str, method: str = "GET", headers: Optional[Dict[str, str]] = None, data: Optional[Dict[str, Any]] = None, timeout: int = 30) -> Tuple[int, Dict[str, Any]]:
    """
    Standard-library HTTP client for Daraja requests.
    Zero external dependencies, robust exception handling, and mockable in unit tests.
    """
    headers = headers or {}
    encoded_data = None
    if data is not None:
        encoded_data = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=encoded_data, headers=headers, method=method)

    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            status_code = response.getcode()
            body = response.read().decode("utf-8")
            try:
                parsed = json.loads(body)
            except json.JSONDecodeError:
                parsed = {"raw": body}
            return status_code, parsed
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8") if error.fp else ""
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"error": body}
        return error.code, parsed
    except urllib.error.URLError as error:
        raise DarajaNetworkError(f"Connection to Safaricom Daraja failed: {error.reason}") from error
    except Exception as error:
        raise DarajaNetworkError(f"Unexpected error communicating with Daraja: {str(error)}") from error


def get_daraja_auth_token(force_refresh: bool = False) -> str:
    """
    Fetches an OAuth 2.0 access token from Daraja, with in-memory/cache reuse.
    Tokens are valid for 3599 seconds; cached for 3300 seconds.
    """
    if getattr(settings, "DARAJA_SIMULATION_MODE", False):
        return "simulated_daraja_access_token_12345"

    cache_key = "daraja_oauth_access_token"
    if not force_refresh:
        cached_token = cache.get(cache_key)
        if cached_token:
            return cached_token

    consumer_key = getattr(settings, "DARAJA_CONSUMER_KEY", "").strip()
    consumer_secret = getattr(settings, "DARAJA_CONSUMER_SECRET", "").strip()

    if not consumer_key or not consumer_secret:
        raise DarajaAuthError(
            "Daraja consumer key or secret is missing. "
            "Please configure DARAJA_CONSUMER_KEY and DARAJA_CONSUMER_SECRET environment variables."
        )

    credentials = f"{consumer_key}:{consumer_secret}"
    encoded_auth = base64.b64encode(credentials.encode("utf-8")).decode("utf-8")

    base_url = get_daraja_base_url()
    url = f"{base_url}/oauth/v1/generate?grant_type=client_credentials"
    headers = {
        "Authorization": f"Basic {encoded_auth}",
        "Accept": "application/json",
    }

    status_code, response_data = _http_request(url, method="GET", headers=headers, timeout=25)

    if status_code != 200 or "access_token" not in response_data:
        error_msg = response_data.get("errorMessage") or response_data.get("error_description") or "Authentication failed"
        raise DarajaAuthError(
            f"Daraja OAuth authentication failed (HTTP {status_code}): {error_msg}",
            raw_response=response_data,
            status_code=status_code,
        )

    token = response_data["access_token"]
    expires_in = int(response_data.get("expires_in", 3599))
    # Cache with safety margin of 300 seconds
    cache_ttl = max(expires_in - 300, 60)
    cache.set(cache_key, token, timeout=cache_ttl)

    return token


def generate_stk_timestamp() -> str:
    """Generates the YYYYMMDDHHmmss timestamp required by Daraja STK push."""
    return datetime.now().strftime("%Y%m%d%H%M%S")


def generate_stk_password(shortcode: str, passkey: str, timestamp: str) -> str:
    """Generates the Base64 password: Base64(Shortcode + Passkey + Timestamp)."""
    raw_str = f"{shortcode}{passkey}{timestamp}"
    return base64.b64encode(raw_str.encode("utf-8")).decode("utf-8")


def _trigger_simulated_callback(
    checkout_id: str,
    merchant_id: str,
    amount: int,
    phone: str,
    delay_seconds: float = 3.5,
) -> None:
    """
    In simulation mode, schedules an asynchronous mock callback execution
    after a short delay to mimic a student approving the STK prompt on their phone.
    """
    def _worker():
        time.sleep(delay_seconds)
        from django.db import close_old_connections
        from finance.services import process_mpesa_stk_callback

        close_old_connections()
        simulated_receipt = f"SIM{uuid.uuid4().hex[:7].upper()}"
        mock_payload = {
            "Body": {
                "stkCallback": {
                    "MerchantRequestID": merchant_id,
                    "CheckoutRequestID": checkout_id,
                    "ResultCode": 0,
                    "ResultDesc": "The service request is processed successfully (Simulated).",
                    "CallbackMetadata": {
                        "Item": [
                            {"Name": "Amount", "Value": amount},
                            {"Name": "MpesaReceiptNumber", "Value": simulated_receipt},
                            {"Name": "TransactionDate", "Value": datetime.now().strftime("%Y%m%d%H%M%S")},
                            {"Name": "PhoneNumber", "Value": phone},
                        ]
                    },
                }
            }
        }
        try:
            process_mpesa_stk_callback(mock_payload)
            logger.info("Simulated M-Pesa STK callback processed for %s (Receipt: %s)", checkout_id, simulated_receipt)
        except Exception as exc:
            logger.exception("Error processing simulated M-Pesa callback: %s", exc)
        finally:
            close_old_connections()

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()


def initiate_stk_push(
    *,
    phone_number: str,
    amount: Decimal,
    account_reference: str,
    transaction_desc: str = "UIMS Fee Payment",
) -> Dict[str, Any]:
    """
    Initiates Lipa Na M-Pesa Online (STK Push) via Daraja API.
    Returns the parsed Daraja response dictionary:
      {
        "MerchantRequestID": "...",
        "CheckoutRequestID": "...",
        "ResponseCode": "0",
        "ResponseDescription": "Success. Request accepted for processing",
        "CustomerMessage": "Success. Request accepted for processing"
      }
    """
    normalized_phone = normalize_phone_number(phone_number)

    # Daraja STK Push expects positive integer amount in KES
    int_amount = int(Decimal(amount).quantize(Decimal("1")))
    if int_amount <= 0:
        raise ValidationError("Payment amount must be at least KES 1.")

    # Daraja field limits
    sanitized_ref = re.sub(r"[^a-zA-Z0-9_\-\/]", "", str(account_reference))[:12] or "UIMS"
    sanitized_desc = re.sub(r"[^a-zA-Z0-9\s]", "", str(transaction_desc))[:13] or "Fee Payment"

    if getattr(settings, "DARAJA_SIMULATION_MODE", False):
        checkout_id = f"ws_CO_SIM_{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:6]}"
        merchant_id = f"SIM_{uuid.uuid4().hex[:10]}"
        _trigger_simulated_callback(checkout_id, merchant_id, int_amount, normalized_phone)
        return {
            "MerchantRequestID": merchant_id,
            "CheckoutRequestID": checkout_id,
            "ResponseCode": "0",
            "ResponseDescription": "Success. Request accepted for processing (Simulation Mode)",
            "CustomerMessage": "Success. Request accepted for processing",
        }

    token = get_daraja_auth_token()

    shortcode = getattr(settings, "DARAJA_BUSINESS_SHORTCODE", "174379").strip()
    passkey = getattr(settings, "DARAJA_PASSKEY", "").strip()
    callback_url = getattr(settings, "DARAJA_CALLBACK_URL", "").strip()

    if not shortcode or not passkey:
        raise DarajaError("Daraja shortcode or passkey is not configured.")

    if not callback_url:
        raise DarajaError("DARAJA_CALLBACK_URL is not configured.")

    timestamp = generate_stk_timestamp()
    password = generate_stk_password(shortcode, passkey, timestamp)

    payload = {
        "BusinessShortCode": shortcode,
        "Password": password,
        "Timestamp": timestamp,
        "TransactionType": "CustomerPayBillOnline",
        "Amount": int_amount,
        "PartyA": normalized_phone,
        "PartyB": shortcode,
        "PhoneNumber": normalized_phone,
        "CallBackURL": callback_url,
        "AccountReference": sanitized_ref,
        "TransactionDesc": sanitized_desc,
    }

    base_url = get_daraja_base_url()
    url = f"{base_url}/mpesa/stkpush/v1/processrequest"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    status_code, response_data = _http_request(url, method="POST", headers=headers, data=payload, timeout=30)

    if status_code != 200 or response_data.get("ResponseCode") != "0":
        error_msg = response_data.get("errorMessage") or response_data.get("ResponseDescription") or "STK Push initiation failed"
        raise DarajaError(
            f"Daraja STK Push failed (HTTP {status_code}): {error_msg}",
            raw_response=response_data,
            status_code=status_code,
        )

    return response_data


def query_stk_status(checkout_request_id: str) -> Dict[str, Any]:
    """
    Queries the status of an STK Push transaction using Daraja's stkpushquery API.
    Useful for background reconciliation or fallback when callback is delayed.
    """
    if getattr(settings, "DARAJA_SIMULATION_MODE", False):
        return {
            "ResponseCode": "0",
            "ResponseDescription": "The service request has been accepted successfully (Simulation)",
            "MerchantRequestID": "SIM_MOCK",
            "CheckoutRequestID": checkout_request_id,
            "ResultCode": "0",
            "ResultDesc": "The service request is processed successfully.",
        }

    token = get_daraja_auth_token()
    shortcode = getattr(settings, "DARAJA_BUSINESS_SHORTCODE", "174379").strip()
    passkey = getattr(settings, "DARAJA_PASSKEY", "").strip()

    timestamp = generate_stk_timestamp()
    password = generate_stk_password(shortcode, passkey, timestamp)

    payload = {
        "BusinessShortCode": shortcode,
        "Password": password,
        "Timestamp": timestamp,
        "CheckoutRequestID": checkout_request_id,
    }

    base_url = get_daraja_base_url()
    url = f"{base_url}/mpesa/stkpushquery/v1/query"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    status_code, response_data = _http_request(url, method="POST", headers=headers, data=payload, timeout=30)
    return response_data
