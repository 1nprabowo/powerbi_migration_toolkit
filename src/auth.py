"""
src/auth.py — Power BI Service Principal Authentication
========================================================
Handles token acquisition for source and target tenants independently.

Usage:
    from src.auth import get_token, get_headers

    token = get_token(cfg, tenant_key="source")   # or tenant_key="target"
    headers = get_headers(cfg, tenant_key="source")

Security:
    - client_secret is resolved from env var if config value starts with "YOUR_"
      Set PBI_SOURCE_SECRET / PBI_TARGET_SECRET before running.
    - Tokens are held in memory only — never written to disk or logged.
    - client_secret never appears in any log output at any level.
    - msal is not used — auth uses requests directly (client credentials grant).
"""

import os
import time
import logging
import requests

from src.exceptions import AuthError

log = logging.getLogger(__name__)

# In-memory token cache: { (tenant_key, tenant_id): {"token": str, "expires_at": float} }
# Key is a tuple to prevent cross-tenant cache collision.
_token_cache: dict = {}


def get_token(cfg: dict, tenant_key: str = "source") -> str:
    """
    Acquire (or return cached) OAuth2 Bearer token for the given tenant.

    Args:
        cfg:        Full config dict (from load_yaml + apply_defaults).
        tenant_key: "source" or "target" — selects which tenant credentials to use.

    Returns:
        Bearer token string, ready to use in Authorization header.

    Raises:
        AuthError: on unsupported auth method, missing env var, or token endpoint failure.
    """
    auth_method = cfg.get("auth", {}).get("method", "service_principal")

    if auth_method != "service_principal":
        raise AuthError(
            f"Auth method '{auth_method}' is not supported for automated migration. "
            f"Set auth.method: service_principal in config.yaml."
        )

    if tenant_key not in ("source", "target"):
        raise AuthError(
            f"Invalid tenant_key '{tenant_key}'. Must be 'source' or 'target'."
        )

    if tenant_key not in cfg:
        raise AuthError(
            f"Config missing '{tenant_key}' section. "
            f"Add it to config/config.yaml."
        )
    tenant_cfg = cfg[tenant_key]
    for _required in ("tenant_id", "client_id", "client_secret", "scope"):
        if _required not in tenant_cfg:
            raise AuthError(
                f"Config missing '{tenant_key}.{_required}'. "
                f"Add it to config/config.yaml."
            )
    tenant_id = tenant_cfg["tenant_id"]
    cache_key = (tenant_key, tenant_id)

    # Return cached token if still valid (60-second buffer)
    cached = _token_cache.get(cache_key)
    if cached and time.time() < cached["expires_at"] - 60:
        log.debug("[auth] Using cached token for %s tenant %s…", tenant_key, tenant_id[:8])
        return cached["token"]

    # Resolve secret — never assign to a variable named after the secret,
    # never pass to log.*
    raw_secret = tenant_cfg["client_secret"]
    if raw_secret is None:
        raise AuthError(
            f"client_secret for tenant '{tenant_key}' is null in config. "
            f"Set a value or use env var PBI_{'SOURCE' if tenant_key == 'source' else 'TARGET'}_SECRET."
        )
    if raw_secret.startswith("YOUR_"):
        env_key = "PBI_SOURCE_SECRET" if tenant_key == "source" else "PBI_TARGET_SECRET"
        raw_secret = os.environ.get(env_key, "")
        if not raw_secret:
            raise AuthError(
                f"client_secret for tenant '{tenant_key}' is a placeholder. "
                f"Export env var {env_key} before running."
            )

    url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
    payload = {
        "grant_type": "client_credentials",
        "client_id": tenant_cfg["client_id"],
        "client_secret": raw_secret,   # never log this variable
        "scope": tenant_cfg["scope"],
    }

    log.info("[auth] Requesting new token for %s tenant %s…", tenant_key, tenant_id[:8])
    try:
        resp = requests.post(url, data=payload, timeout=15)
    except requests.exceptions.RequestException as exc:
        raise AuthError(
            f"Token endpoint unreachable for tenant '{tenant_key}': {exc}"
        ) from exc

    if resp.status_code != 200:
        raise AuthError(
            f"Token request failed [{resp.status_code}] for tenant '{tenant_key}'. "
            f"Verify {tenant_key}.tenant_id and SP credentials."
        )

    try:
        data = resp.json()
        token = data["access_token"]
        if not token:
            raise AuthError(
                f"Token endpoint returned empty access_token for tenant '{tenant_key}'."
            )
        expires_in = int(data.get("expires_in", 3600))
    except (ValueError, KeyError) as exc:
        raise AuthError(
            f"Token endpoint returned malformed response for tenant '{tenant_key}'."
        ) from exc

    _token_cache[cache_key] = {
        "token": token,
        "expires_at": time.time() + expires_in,
    }

    log.info("[auth] Token acquired for %s tenant (expires in %ds)", tenant_key, expires_in)
    return token


def get_headers(cfg: dict, tenant_key: str = "source") -> dict:
    """
    Convenience wrapper — returns ready-to-use request headers.

    Args:
        cfg:        Full config dict.
        tenant_key: "source" or "target".

    Returns:
        dict with Authorization and Content-Type headers.
    """
    return {
        "Authorization": f"Bearer {get_token(cfg, tenant_key)}",
        "Content-Type": "application/json",
    }

