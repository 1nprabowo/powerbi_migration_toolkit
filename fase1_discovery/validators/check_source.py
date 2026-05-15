"""
fase1_discovery/validators/check_source.py
Single-probe connectivity check for the source Power BI tenant.
Uses requests.get directly — no retry loop (pre-flight, not migration).
"""
import requests

from fase1_discovery.validators import ValidationResult
from src.auth import get_headers
from src.exceptions import AuthError


def check_source_connectivity(cfg: dict) -> ValidationResult:
    base_url = cfg["source"]["base_url"]
    timeout = cfg.get("api", {}).get("request_timeout_seconds", 30)
    try:
        headers = get_headers(cfg, tenant_key="source")
        resp = requests.get(
            f"{base_url}/groups",
            params={"$top": 1},
            headers=headers,
            timeout=timeout,
        )
        if resp.status_code == 200:
            return ValidationResult(
                name="check_source_connectivity",
                passed=True,
                message="Source tenant reachable",
                severity="warning",
            )
        return ValidationResult(
            name="check_source_connectivity",
            passed=False,
            message=f"Source tenant unreachable: {resp.status_code}. Verify source.tenant_id and SP credentials.",
            severity="error",
        )
    except requests.exceptions.Timeout:
        return ValidationResult(
            name="check_source_connectivity",
            passed=False,
            message="Source tenant unreachable: timeout. Verify source.tenant_id and SP credentials.",
            severity="error",
        )
    except requests.exceptions.ConnectionError:
        return ValidationResult(
            name="check_source_connectivity",
            passed=False,
            message="Source tenant unreachable: connection error. Verify source.tenant_id and SP credentials.",
            severity="error",
        )
    except requests.exceptions.RequestException as exc:
        return ValidationResult(
            name="check_source_connectivity",
            passed=False,
            message=f"Source tenant unreachable: request error ({type(exc).__name__}). Check source.base_url in config.",
            severity="error",
        )
    except AuthError as exc:
        return ValidationResult(
            name="check_source_connectivity",
            passed=False,
            message=f"Source tenant auth failed: {exc}",
            severity="error",
        )
