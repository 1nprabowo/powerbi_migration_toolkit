"""
src/utils/retry.py — HTTP Retry + Rate-Limit Handler
=====================================================
Wraps requests calls with exponential backoff and 429 handling.
Power BI REST API enforces rate limits — this prevents script crashes.

Usage:
    from src.utils.retry import api_get, api_post, api_patch

    data = api_get(url, headers=headers, cfg=api_cfg)
"""

import time
import logging
import requests

logger = logging.getLogger(__name__)


def _request(method: str, url: str, cfg: dict, **kwargs) -> requests.Response:
    """
    Internal: execute an HTTP request with retry + backoff.

    Args:
        method: "GET", "POST", "PATCH", "DELETE"
        url:    Full endpoint URL
        cfg:    api section from config.yaml (retry_max, retry_backoff_seconds, etc.)
        **kwargs: Passed directly to requests (headers, json, params, etc.)

    Returns:
        requests.Response with status_code 2xx.

    Raises:
        requests.HTTPError: if all retries are exhausted.
    """
    max_retries = cfg.get("retry_max", 5)
    backoff = cfg.get("retry_backoff_seconds", 2)
    rate_pause = cfg.get("rate_limit_pause_seconds", 60)
    timeout = cfg.get("request_timeout_seconds", 30)

    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.request(method, url, timeout=timeout, **kwargs)

            # 429 Too Many Requests — pause and retry
            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", rate_pause))
                logger.warning(
                    f"[retry] 429 Rate limit hit. Waiting {retry_after}s "
                    f"(attempt {attempt}/{max_retries}) → {url}"
                )
                time.sleep(retry_after)
                continue

            # 5xx Server Error — exponential backoff
            if resp.status_code >= 500:
                wait = backoff * (2 ** (attempt - 1))
                logger.warning(
                    f"[retry] {resp.status_code} server error. "
                    f"Retrying in {wait}s (attempt {attempt}/{max_retries}) → {url}"
                )
                time.sleep(wait)
                continue

            # Raise for 4xx errors (not 429) — these won't improve with retry
            resp.raise_for_status()
            return resp

        except requests.ConnectionError as e:
            wait = backoff * (2 ** (attempt - 1))
            logger.warning(
                f"[retry] Connection error (attempt {attempt}/{max_retries}): {e}. "
                f"Retrying in {wait}s…"
            )
            time.sleep(wait)

    raise requests.HTTPError(
        f"All {max_retries} retries exhausted for {method} {url}"
    )


def api_get(url: str, headers: dict, cfg: dict, params: dict = None) -> dict:
    """GET request → returns parsed JSON dict."""
    resp = _request("GET", url, cfg, headers=headers, params=params)
    return resp.json()


def api_post(url: str, headers: dict, cfg: dict, payload: dict = None) -> dict:
    """POST request → returns parsed JSON dict."""
    resp = _request("POST", url, cfg, headers=headers, json=payload)
    return resp.json()


def api_patch(url: str, headers: dict, cfg: dict, payload: dict = None) -> requests.Response:
    """PATCH request → returns raw Response (caller checks status)."""
    return _request("PATCH", url, cfg, headers=headers, json=payload)
