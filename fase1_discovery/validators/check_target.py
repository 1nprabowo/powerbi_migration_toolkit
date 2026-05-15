"""
fase1_discovery/validators/check_target.py
Single-probe connectivity check for the target Power BI tenant.
Uses requests.get directly — no retry loop (pre-flight, not migration).
"""
import requests

from fase1_discovery.validators import ValidationResult
from src.auth import get_headers
from src.exceptions import AuthError


def check_target_connectivity(cfg: dict) -> ValidationResult:
    base_url = cfg["target"]["base_url"]
    timeout = cfg.get("api", {}).get("request_timeout_seconds", 30)
    try:
        headers = get_headers(cfg, tenant_key="target")
        resp = requests.get(
            f"{base_url}/groups",
            params={"$top": 1},
            headers=headers,
            timeout=timeout,
        )
        if resp.status_code == 200:
            return ValidationResult(
                name="check_target_connectivity",
                passed=True,
                message="Target tenant reachable",
                severity="warning",
            )
        return ValidationResult(
            name="check_target_connectivity",
            passed=False,
            message=f"Target tenant unreachable: {resp.status_code}. Verify target.tenant_id and SP credentials.",
            severity="error",
        )
    except requests.exceptions.Timeout:
        return ValidationResult(
            name="check_target_connectivity",
            passed=False,
            message="Target tenant unreachable: timeout. Verify target.tenant_id and SP credentials.",
            severity="error",
        )
    except requests.exceptions.ConnectionError:
        return ValidationResult(
            name="check_target_connectivity",
            passed=False,
            message="Target tenant unreachable: connection error. Verify target.tenant_id and SP credentials.",
            severity="error",
        )
    except requests.exceptions.RequestException as exc:
        return ValidationResult(
            name="check_target_connectivity",
            passed=False,
            message=f"Target tenant unreachable: request error ({type(exc).__name__}). Check target.base_url in config.",
            severity="error",
        )
    except AuthError as exc:
        return ValidationResult(
            name="check_target_connectivity",
            passed=False,
            message=f"Target tenant auth failed: {exc}",
            severity="error",
        )
