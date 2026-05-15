"""
src/exceptions.py — Toolkit Exception Hierarchy
================================================
All domain errors in the toolkit raise a subclass of MigrationError.
Never raise bare Exception or ValueError for migration-domain failures.

Usage:
    from src.exceptions import ConfigError, AuthError, ApiError

    raise ConfigError("Missing required key 'source.tenant_id'. Add to config/config.yaml.")
    raise AuthError("Token request failed [401]. Verify SP credentials.")
    raise ApiError("API call failed [404]: endpoint /groups/abc not found.")

Note: Plain string messages only. No details dict — keep message strings
actionable by including the exact key, status code, or file path inline.
"""


class MigrationError(Exception):
    """Base for all toolkit exceptions. Never raise this directly — use a subclass."""


class ConfigError(MigrationError):
    """Raised by validate_config() and load_yaml() on missing or invalid config keys.
    Message must identify the exact missing key and what the operator should do."""


class AuthError(MigrationError):
    """Raised by get_token() on HTTP 4xx/5xx from the token endpoint, or a missing
    env var. Message must never contain credentials, tokens, or client_secret values."""


class ApiError(MigrationError):
    """Raised by api_get/api_post/api_patch on non-retryable HTTP errors (4xx, not 429).
    Message should include status_code, endpoint, and a truncated response body."""
