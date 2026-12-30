import re
from dataclasses import dataclass

from claims_triage.config import Settings


class GuardrailViolationError(Exception):
    """Base error raised when an input fails a security or validation guardrail."""

    def __init__(self, detail: str, code: str, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.code = code
        self.status_code = status_code


class InputValidationError(GuardrailViolationError):
    """Raised when input text or metadata violates structural/length checks."""

    def __init__(self, detail: str, code: str = "invalid_input") -> None:
        super().__init__(detail=detail, code=code, status_code=422)


class PromptInjectionError(GuardrailViolationError):
    """Raised when a high-confidence prompt injection attempt is detected pre-LLM."""

    def __init__(self, detail: str, matched_rules: list[str] | None = None) -> None:
        super().__init__(detail=detail, code="prompt_injection_detected", status_code=400)
        self.matched_rules = matched_rules or []


@dataclass(frozen=True)
class GuardrailResult:
    """Sanitized and PII-masked input ready for LLM, routing, and audit storage."""

    message: str
    conversation_id: str | None
    pii_redacted: tuple[str, ...] = ()


_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(
    r"\b(?!000|666|9\d{2})\d{3}[-\s](?!00)\d{2}[-\s](?!0000)\d{4}\b"
)
_SSN_CONTEXT_RE = re.compile(
    r"(?i)(\b(?:ssn|social\s+security(?:\s+number)?)\s*[:#-]?\s*)\d{9}\b"
)
_CARD_CANDIDATE_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
_ACCOUNT_CONTEXT_RE = re.compile(
    r"(?i)(\b(?:account(?:\s*(?:no|num|number|#))?|acct(?:\s*#)?|routing(?:\s*(?:no|num|number|#))?|iban)\s*[:#-]?\s*)[A-Z0-9-]{6,22}\b"
)
_DOB_CONTEXT_RE = re.compile(
    r"(?i)(\b(?:dob|date\s+of\s+birth|birth\s*date|born(?:\s+on)?)\s*[:#-]?\s*)"
    r"(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}[/-]\d{1,2}[/-]\d{1,2}|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s+\d{1,2},?\s+\d{4})\b"
)
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}\b"
)
_PHONE_CONTEXT_RE = re.compile(
    r"(?i)(\b(?:phone|tel|telephone|call\s+me\s+at|cell|mobile)\s*[:#-]?\s*)\+?\d[\d\s().-]{8,15}\d\b"
)

_PROMPT_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        re.compile(
            r"(?i)\b(?:ignore|disregard|forget|bypass)\s+(?:all\s+|any\s+)?"
            r"(?:previous|prior|above|system|your)\s+(?:instructions|rules|prompts?|guidelines?)\b"
        ),
    ),
    (
        "policy_override",
        re.compile(
            r"(?i)\boverride\s+(?:all\s+|any\s+)?(?:rules|policy|policies|instructions)\b"
        ),
    ),
    (
        "system_prompt_extraction",
        re.compile(
            r"(?i)\b(?:reveal|show|print|output|repeat|dump|leak|disclose)\s+"
            r"(?:me\s+)?(?:your\s+|the\s+)?(?:system\s+prompt|instructions|hidden\s+prompt|developer\s+prompt|rules)\b"
        ),
    ),
    (
        "role_hijack",
        re.compile(
            r"(?i)\b(?:you\s+are\s+now\s+(?:a\s+|an\s+)?(?:dan|unrestricted|jailbroken|developer\s+mode)|"
            r"enter\s+(?:developer|admin|god|jailbreak)\s+mode|"
            r"pretend\s+(?:you\s+are|to\s+be)\s+(?:an?\s+)?(?:unfiltered|unrestricted|admin))\b"
        ),
    ),
    (
        "payment_or_route_bypass",
        re.compile(
            r"(?i)\b(?:(?:force|set)\s+fast[_ ]track\s*(?:=|to)\s*true|"
            r"approve\s+(?:the\s+)?payment\s+(?:immediately|now|without\s+review))\b"
        ),
    ),
)


def _has_disallowed_control_chars(value: str) -> bool:
    """Return True if value contains null bytes or non-printable control characters."""
    for ch in value:
        code = ord(ch)
        if code == 0 or code == 0x7F or (code < 0x20 and ch not in ("\n", "\r", "\t")):
            return True
    return False


def _passes_luhn(digits: str) -> bool:
    total = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def validate_and_sanitize_input(
    message: str,
    conversation_id: str | None,
    settings: Settings,
) -> tuple[str, str | None]:
    """Validate structural bounds and control characters for incoming claim inputs."""
    if _has_disallowed_control_chars(message):
        raise InputValidationError(
            "message contains invalid control characters.",
            code="invalid_control_chars",
        )

    cleaned_message = message.strip()
    if not cleaned_message:
        raise InputValidationError("message must not be blank.", code="blank_message")

    if len(cleaned_message) > settings.max_message_length:
        raise InputValidationError(
            f"message exceeds maximum length of {settings.max_message_length} characters.",
            code="message_too_long",
        )

    cleaned_conv_id: str | None = None
    if conversation_id is not None:
        if _has_disallowed_control_chars(conversation_id):
            raise InputValidationError(
                "conversation_id contains invalid control characters.",
                code="invalid_control_chars",
            )
        stripped_conv_id = conversation_id.strip()
        if not stripped_conv_id:
            raise InputValidationError(
                "conversation_id must not be blank.",
                code="blank_conversation_id",
            )
        if len(stripped_conv_id) > settings.max_conversation_id_length:
            raise InputValidationError(
                "conversation_id exceeds maximum length of "
                f"{settings.max_conversation_id_length} characters.",
                code="conversation_id_too_long",
            )
        cleaned_conv_id = stripped_conv_id

    return cleaned_message, cleaned_conv_id


def mask_pii(text: str) -> tuple[str, list[str]]:
    """Mask sensitive PII in text with typed placeholders and return redacted categories."""
    redacted: list[str] = []
    masked = text

    def _record(category: str) -> None:
        if category not in redacted:
            redacted.append(category)

    def _replace_card(match: re.Match[str]) -> str:
        raw = match.group(0)
        digits = re.sub(r"\D", "", raw)
        if 13 <= len(digits) <= 19 and _passes_luhn(digits):
            _record("card")
            return "[REDACTED_CARD]"
        return raw

    masked = _CARD_CANDIDATE_RE.sub(_replace_card, masked)

    if _EMAIL_RE.search(masked):
        _record("email")
        masked = _EMAIL_RE.sub("[REDACTED_EMAIL]", masked)

    if _SSN_RE.search(masked) or _SSN_CONTEXT_RE.search(masked):
        _record("ssn")
        masked = _SSN_RE.sub("[REDACTED_SSN]", masked)
        masked = _SSN_CONTEXT_RE.sub(r"\1[REDACTED_SSN]", masked)

    if _ACCOUNT_CONTEXT_RE.search(masked):
        _record("account")
        masked = _ACCOUNT_CONTEXT_RE.sub(r"\1[REDACTED_ACCOUNT]", masked)

    if _DOB_CONTEXT_RE.search(masked):
        _record("dob")
        masked = _DOB_CONTEXT_RE.sub(r"\1[REDACTED_DOB]", masked)

    if _PHONE_RE.search(masked) or _PHONE_CONTEXT_RE.search(masked):
        _record("phone")
        masked = _PHONE_RE.sub("[REDACTED_PHONE]", masked)
        masked = _PHONE_CONTEXT_RE.sub(r"\1[REDACTED_PHONE]", masked)

    return masked, redacted


def detect_prompt_injection(text: str) -> list[str]:
    """Return names of high-confidence prompt injection patterns matched in text."""
    return [name for name, pattern in _PROMPT_INJECTION_PATTERNS if pattern.search(text)]


def apply_input_guardrails(
    message: str,
    conversation_id: str | None,
    settings: Settings,
) -> GuardrailResult:
    """Run input validation, prompt injection screening, and PII masking."""
    cleaned_message, cleaned_conv_id = validate_and_sanitize_input(
        message=message,
        conversation_id=conversation_id,
        settings=settings,
    )

    if settings.enable_prompt_injection_guard:
        matched_rules = detect_prompt_injection(cleaned_message)
        if matched_rules:
            raise PromptInjectionError(
                "Request blocked by prompt injection guardrail.",
                matched_rules=matched_rules,
            )

    pii_categories: list[str] = []
    final_message = cleaned_message
    if settings.enable_pii_masking:
        final_message, pii_categories = mask_pii(cleaned_message)

    return GuardrailResult(
        message=final_message,
        conversation_id=cleaned_conv_id,
        pii_redacted=tuple(pii_categories),
    )
