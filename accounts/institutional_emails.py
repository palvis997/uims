import re
from typing import Optional
from django.contrib.auth import get_user_model

STUDENT_EMAIL_DOMAIN = "studentskyu.ac.ke"
STAFF_EMAIL_DOMAIN = "kyu.ac.ke"


def extract_admission_identifier(admission_number: str) -> str:
    """
    Extracts a clean student identifier from their university admission number.
    Examples:
      - CT100/G/23456/26 -> 23456
      - TEST/2026/001    -> 001
      - CIT-221-012/2024 -> 012
      - 31456            -> 31456
    """
    if not admission_number:
        return "student"

    parts = str(admission_number).strip().split("/")
    if len(parts) >= 3:
        # Most Kenyan universities format as COURSE/CATEGORY/SERIAL/YEAR
        # Serial number is index 2
        candidate = re.sub(r"[^a-zA-Z0-9]", "", parts[2])
        if candidate:
            return candidate.lower()

    # Fallback: find any contiguous digits or alphanumeric slug
    digits = re.findall(r"\d+", str(admission_number))
    if digits:
        # Pick the longest group of digits (likely the serial number)
        longest = max(digits, key=len)
        return longest

    clean = re.sub(r"[^a-zA-Z0-9]", "", str(admission_number)).lower()
    return clean or "student"


def generate_student_institutional_email(last_name: str, admission_number: str) -> str:
    """
    Generates official student institutional email:
    Format: <surname>.<admission_id>@studentskyu.ac.ke
    Example: Muruga + CT100/G/23456/26 -> muruga.23456@studentskyu.ac.ke
    """
    clean_last = re.sub(r"[^a-zA-Z]", "", str(last_name or "student")).lower()
    adm_id = extract_admission_identifier(admission_number)
    return f"{clean_last}.{adm_id}@{STUDENT_EMAIL_DOMAIN}"


def generate_staff_institutional_email(first_name: str, last_name: str, staff_number: Optional[str] = None) -> str:
    """
    Generates official staff/lecturer institutional email:
    Format: <first_name>.<last_name>@kyu.ac.ke
    Example: James + Mwangi -> james.mwangi@kyu.ac.ke
    """
    clean_first = re.sub(r"[^a-zA-Z]", "", str(first_name or "staff")).lower()
    clean_last = re.sub(r"[^a-zA-Z]", "", str(last_name or "member")).lower()
    return f"{clean_first}.{clean_last}@{STAFF_EMAIL_DOMAIN}"
