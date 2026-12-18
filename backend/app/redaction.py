from __future__ import annotations

import re

VENDOR_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("vendor_name:proofline", re.compile(r"\bproofline(?:[-_]?bot|[-_]?ai)?\b", re.IGNORECASE)),
    ("vendor_name:kian", re.compile(r"\bkian\b", re.IGNORECASE)),
    ("vendor_name:coderabbit", re.compile(r"\bcoderabbit(?:ai)?(?:\[bot\])?\b", re.IGNORECASE)),
    ("vendor_name:greptile", re.compile(r"\bgreptile(?:[-_]?apps?)?(?:\[bot\])?\b", re.IGNORECASE)),
    ("vendor_name:copilot", re.compile(r"\bgithub\s+copilot\b", re.IGNORECASE)),
    ("vendor_name:sourcery", re.compile(r"\bsourcery(?:-ai)?(?:\[bot\])?\b", re.IGNORECASE)),
    ("vendor_name:ellipsis", re.compile(r"\bellipsis(?:-dev)?(?:\[bot\])?\b", re.IGNORECASE)),
    ("vendor_name:qodo", re.compile(r"\bqodo(?:-merge)?(?:\[bot\])?\b", re.IGNORECASE)),
]

HANDLE_AND_URL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("url:github_pr", re.compile(r"https?://github\.com/[^\s)\]>]+", re.IGNORECASE)),
    ("url:proofline", re.compile(r"https?://(?:www\.|app\.)?proofline\.sh[^\s)\]>]*", re.IGNORECASE)),
    ("url:coderabbit", re.compile(r"https?://(?:www\.|app\.)?coderabbit\.ai[^\s)\]>]*", re.IGNORECASE)),
    ("url:greptile", re.compile(r"https?://(?:www\.|app\.)?greptile\.com[^\s)\]>]*", re.IGNORECASE)),
    ("handle:bot", re.compile(r"@[A-Za-z0-9_-]+\[bot\]", re.IGNORECASE)),
    ("secret:token", re.compile(r"\b(?:ghp|gho|ghs|sk|pk|pl|sd)_[A-Za-z0-9_-]{12,}\b")),
    ("secret:bearer", re.compile(r"Bearer\s+[A-Za-z0-9._-]{16,}", re.IGNORECASE)),
]

RESIDUAL_BRANDING_CUES: list[tuple[str, re.Pattern[str]]] = [
    ("cue:walkthrough_badge", re.compile(r"<!--\s*This is an auto-generated comment", re.IGNORECASE)),
    ("cue:summary_by_ai", re.compile(r"Summary by\s+\[?REDACTED", re.IGNORECASE)),
    ("cue:fingerprinted_footer", re.compile(r"Finished reviewing|Powered by\s+\[?REDACTED", re.IGNORECASE)),
    ("cue:rule_id_footer", re.compile(r"rules-applied|Rule revision:", re.IGNORECASE)),
]

CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_review_text(
    raw_text: str, *, extra_terms: list[str] | None = None
) -> tuple[str, list[str]]:
    """Strip vendor names, handles, sensitive URLs, and token-like strings for blind grading."""
    sanitized = raw_text or ""
    flags: list[str] = []

    for label, pattern in VENDOR_PATTERNS:
        if pattern.search(sanitized):
            flags.append(label)
            sanitized = pattern.sub("[REDACTED-REVIEWER]", sanitized)

    if extra_terms:
        for term in extra_terms:
            cleaned = term.strip()
            if len(cleaned) < 3:
                continue
            pat = re.compile(re.escape(cleaned), re.IGNORECASE)
            if pat.search(sanitized):
                flags.append("provider_alias_redacted")
                sanitized = pat.sub("[REDACTED-REVIEWER]", sanitized)

    for label, pattern in HANDLE_AND_URL_PATTERNS:
        if pattern.search(sanitized):
            flags.append(label)
            replacement = "[REDACTED-SECRET]" if label.startswith("secret:") else "[REDACTED-LINK]"
            sanitized = pattern.sub(replacement, sanitized)

    for label, pattern in RESIDUAL_BRANDING_CUES:
        if pattern.search(sanitized):
            flags.append(label)

    # Deduplicate flags deterministically
    unique_flags = list(dict.fromkeys(flags))
    return sanitized, unique_flags


def scrub_secrets_for_log(text: str) -> str:
    """Ensure token-like values are never emitted in logs or exports."""
    out = text
    for label, pattern in HANDLE_AND_URL_PATTERNS:
        if label.startswith("secret:"):
            out = pattern.sub("[REDACTED-SECRET]", out)
    return out


def escape_csv_cell(value: object) -> str:
    """Prevent spreadsheet formula injection in exported CSV cells."""
    text = "" if value is None else str(value)
    if text and text[0] in CSV_FORMULA_PREFIXES:
        return "'" + text
    return text
