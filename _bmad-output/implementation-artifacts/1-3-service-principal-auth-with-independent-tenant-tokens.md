# Story 1.3: Service Principal Auth with Independent Tenant Tokens

Status: done

## Story

As an operator,
I want to authenticate to source and target tenants via Service Principal without any interactive login,
so that the toolkit can run non-interactively in automated environments.

## Acceptance Criteria

1. `src/auth.py` is modified: `get_token` signature changes to `get_token(cfg: dict, tenant_key: str = "source") -> str`
2. When `cfg["auth"]["method"] == "service_principal"`, `get_token` sends POST to `https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token` using `client_credentials` grant with `requests` directly (`msal` never imported, never called)
3. Source and target credentials are always read from `cfg[tenant_key]` (e.g. `cfg["source"]` or `cfg["target"]`) — never crossed
4. Tokens are returned as plain strings held in memory only — never written to disk or logged
5. `client_secret` never appears in any log output at any log level
6. When `cfg["auth"]["method"] == "oauth2"`, `AuthError` is raised with message: `"OAuth2 auth is not supported for automated migration. Set auth.method: service_principal in config.yaml."`
7. `AuthError` (from `src.exceptions`) is raised with a clear message on HTTP 4xx/5xx from the token endpoint, and on missing env var — `RuntimeError` is no longer raised anywhere in this file
8. Secrets starting with `YOUR_` in config resolve from env vars: `tenant_key="source"` → `PBI_SOURCE_SECRET`, `tenant_key="target"` → `PBI_TARGET_SECRET`
9. `get_headers(cfg, tenant_key)` is updated to match the new signature (breaking change — documented below)
10. Unit tests in `tests/test_auth.py` cover: SP branch success, token caching hit, OAuth2 raises `AuthError`, missing env var raises `AuthError`, token endpoint 4xx raises `AuthError`

## Tasks / Subtasks

- [x] Task 1: Rewrite `src/auth.py` (AC: 1–9)
  - [x] Change `get_token` signature to `get_token(cfg: dict, tenant_key: str = "source") -> str`
  - [x] Add branch on `cfg["auth"]["method"]`: `"service_principal"` → SP logic; anything else → raise `AuthError`
  - [x] SP branch: read `tenant_cfg = cfg[tenant_key]`, extract `tenant_id`, `client_id`, `client_secret`, `scope`
  - [x] Env var resolution: if `client_secret.startswith("YOUR_")` → use `PBI_SOURCE_SECRET` (source) or `PBI_TARGET_SECRET` (target); raise `AuthError` if env var is empty/missing
  - [x] Token caching: cache key = `(tenant_key, tenant_id)` tuple to prevent cross-tenant cache hits
  - [x] Replace all `raise RuntimeError(...)` with `raise AuthError(...)` from `src.exceptions`
  - [x] Ensure `client_secret` value never passed to `log.*` at any level
  - [x] Update `get_headers(cfg: dict, tenant_key: str = "source") -> dict` to call new `get_token(cfg, tenant_key)`
- [x] Task 2: Write unit tests `tests/test_auth.py` (AC: 10)
  - [x] Test SP branch success: mock `requests.post` returns 200 with `{"access_token": "tok", "expires_in": 3600}`
  - [x] Test token cache hit: second call with same tenant_key returns cached token, `requests.post` called only once
  - [x] Test cache isolation: source and target tokens cached independently (different `tenant_key`)
  - [x] Test OAuth2 raises `AuthError` with correct message
  - [x] Test missing env var raises `AuthError` (secret starts with `YOUR_`, env var not set)
  - [x] Test token endpoint 401 raises `AuthError`
  - [x] Test token endpoint 500 raises `AuthError`
  - [x] Test `client_secret` not in `AuthError` message (NFR5)

## Dev Notes

### Full Rewrite of `src/auth.py`

Replace the entire file. The existing logic (client_credentials grant, caching, env var resolution) is preserved and enhanced — not thrown away.

**Key structural changes:**

1. `get_token(tenant_cfg: dict)` → `get_token(cfg: dict, tenant_key: str = "source") -> str`
2. Cache key: was `tenant_id` string → now `(tenant_key, tenant_id)` tuple (prevents source/target collision if both share the same tenant ID in edge cases)
3. `raise RuntimeError(...)` → `raise AuthError(...)` in all paths
4. `get_headers(tenant_cfg)` → `get_headers(cfg, tenant_key="source")`

**Implementation pattern:**

```python
from src.exceptions import AuthError

def get_token(cfg: dict, tenant_key: str = "source") -> str:
    auth_method = cfg.get("auth", {}).get("method", "service_principal")

    if auth_method != "service_principal":
        raise AuthError(
            f"Auth method '{auth_method}' is not supported for automated migration. "
            f"Set auth.method: service_principal in config.yaml."
        )

    tenant_cfg = cfg[tenant_key]
    tenant_id = tenant_cfg["tenant_id"]
    cache_key = (tenant_key, tenant_id)

    # Return cached token if still valid (60-second buffer)
    cached = _token_cache.get(cache_key)
    if cached and time.time() < cached["expires_at"] - 60:
        log.debug("[auth] Using cached token for %s tenant %s…", tenant_key, tenant_id[:8])
        return cached["token"]

    # Resolve secret — never log it
    secret = tenant_cfg["client_secret"]
    if secret.startswith("YOUR_"):
        env_key = "PBI_SOURCE_SECRET" if tenant_key == "source" else "PBI_TARGET_SECRET"
        secret = os.environ.get(env_key, "")
        if not secret:
            raise AuthError(
                f"client_secret for tenant '{tenant_key}' is a placeholder. "
                f"Export env var {env_key} before running."
            )

    url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
    payload = {
        "grant_type": "client_credentials",
        "client_id": tenant_cfg["client_id"],
        "client_secret": secret,   # never log this variable
        "scope": tenant_cfg["scope"],
    }

    log.info("[auth] Requesting new token for %s tenant %s…", tenant_key, tenant_id[:8])
    resp = requests.post(url, data=payload, timeout=15)

    if resp.status_code != 200:
        raise AuthError(
            f"Token request failed [{resp.status_code}] for tenant '{tenant_key}'. "
            f"Verify {tenant_key}.tenant_id and SP credentials. Response: {resp.text[:200]}"
        )

    data = resp.json()
    token = data["access_token"]
    expires_in = int(data.get("expires_in", 3600))

    _token_cache[cache_key] = {"token": token, "expires_at": time.time() + expires_in}
    log.info("[auth] Token acquired for %s tenant (expires in %ds)", tenant_key, expires_in)
    return token


def get_headers(cfg: dict, tenant_key: str = "source") -> dict:
    return {
        "Authorization": f"Bearer {get_token(cfg, tenant_key)}",
        "Content-Type": "application/json",
    }
```

### Breaking Change: `get_headers` Signature

**Old:** `get_headers(tenant_cfg: dict)` — callers pass `cfg["source"]` or `cfg["target"]`
**New:** `get_headers(cfg: dict, tenant_key: str = "source")` — callers pass full `cfg` + key

**Existing callers that break** (all read their own yaml at module level — not yet integrated with Story 1.4 pipeline):
- `fase1_discovery/inventory.py` — `get_headers(cfg["source"])`
- `fase4_uat/uat_compare.py` — `get_headers(cfg["source"])` and `get_headers(cfg["target"])`

**These will be fixed in their respective stories** (2.1, 6.1). Until then, running those modules standalone (not via `run_wave.py`) will fail at the `get_headers` call with a `KeyError` on `auth`. This is expected and acceptable — Story 1.4 wires the full pipeline.

**Do not add backward-compat shims** — they mask the problem and will confuse the Story 2.1 developer.

### Logger Pattern

```python
import logging
log = logging.getLogger(__name__)
```

Use `%s` style formatting (not f-strings) in log calls — this is the pattern in `src/utils/retry.py` and prevents accidental secret interpolation at log construction time.

### What NOT to Do

- Do NOT import `msal` — anywhere, at any level, even in a comment showing an alternative
- Do NOT log `secret`, `client_secret`, `payload`, or any variable that holds credential values
- Do NOT store tokens to disk — in-memory `_token_cache` dict only
- Do NOT add a backward-compat `get_token(tenant_cfg)` alias — the old signature is gone
- Do NOT change the `_token_cache` dict to a class or object — plain module-level dict is correct
- Do NOT call `validate_config()` from inside `get_token()` — assume cfg was already validated

### Testing Notes

- Use `unittest.mock.patch("src.auth.requests.post")` to mock the HTTP call
- Test cache hit by calling `get_token` twice with the same `tenant_key` and asserting `requests.post` call count is 1
- Test cache isolation by calling with `tenant_key="source"` then `tenant_key="target"` using different `tenant_id` values — each should call `requests.post` once
- For env var tests: use `monkeypatch.delenv("PBI_SOURCE_SECRET", raising=False)` and `monkeypatch.setenv("PBI_SOURCE_SECRET", "test-secret")`
- For `client_secret not in error message` test: craft a cfg where the token endpoint returns 401, catch `AuthError`, assert `"my-secret"` not in `str(exc)`
- Minimal valid cfg fixture for tests:
  ```python
  def _cfg(method="service_principal", source_secret="real-secret"):
      return {
          "auth": {"method": method},
          "source": {
              "tenant_id": "src-tid",
              "client_id": "src-cid",
              "client_secret": source_secret,
              "scope": "https://analysis.windows.net/powerbi/api/.default",
          },
          "target": {
              "tenant_id": "tgt-tid",
              "client_id": "tgt-cid",
              "client_secret": "tgt-secret",
              "scope": "https://analysis.windows.net/powerbi/api/.default",
          },
      }
  ```
- **Important: clear `_token_cache` between tests** — add a `@pytest.fixture(autouse=True)` that calls `src.auth._token_cache.clear()` to prevent cache bleed between tests

### Project Structure Notes

- Modified: `src/auth.py` (full rewrite, same file)
- New: `tests/test_auth.py`
- No changes to any other file in this story

### References

- `AuthError` source: [src/exceptions.py](../../../src/exceptions.py)
- Architecture — Auth abstraction decision: [architecture.md](../../planning-artifacts/architecture.md) — "Authentication & Security" section
- Token endpoint: `https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token`
- `requests` is already in `environment.yml` and available in `.venv`
- Story 1.1 established `AuthError`; Story 1.2 established `cfg["auth"]["method"]` in config

## Dev Agent Record

### Agent Model Used

Claude Sonnet 4.6

### Debug Log References

### Completion Notes List

- Rewrote `src/auth.py`: new signature `get_token(cfg, tenant_key="source")`, SP branch only, `AuthError` replaces all `RuntimeError`, cache key changed to `(tenant_key, tenant_id)` tuple, `%s` logging style, `client_secret` never logged.
- `get_headers(cfg, tenant_key="source")` updated to match; old `get_headers(tenant_cfg)` signature gone.
- Breaking change: `fase1_discovery/inventory.py` and `fase4_uat/uat_compare.py` still call old `get_headers(cfg["source"])` — these will fail at runtime until Stories 2.1 and 6.1 fix them. Expected and documented.
- 24 new tests in `tests/test_auth.py` — all passing. Full regression: 65/65.
- Installed `requests` in `.venv` (required for tests since existing modules weren't importable without it).

### File List

- src/auth.py (modified — full rewrite)
- tests/test_auth.py (new)

### Review Findings

- [x] [Review][Patch] expires_in = int(...) outside try block — moved inside try; uncaught ValueError fixed [src/auth.py:109]
- [x] [Review][Patch] cfg[tenant_key] raises raw KeyError if source/target section missing — added explicit guard raising AuthError [src/auth.py:33]
- [x] [Review][Patch] raw_secret is None crashes with AttributeError on .startswith() — added None guard before startswith call [src/auth.py:44]
- [x] [Review][Patch] requests.post network errors (ConnectionError, Timeout) not caught — wrapped in try/except raising AuthError [src/auth.py:60]
- [x] [Review][Patch] Empty or None access_token silently cached and returned — added falsy check raising AuthError [src/auth.py:103]
- [x] [Review][Patch] SECURITY: resp.text[:200] in AuthError message may echo client_secret — removed resp.text from all AuthError messages [src/auth.py:65,68]
- [x] [Review][Defer] tenant_id not validated as UUID before URL construction — SSRF risk [src/auth.py:50] — deferred; validate_config is the right gate; UUID check belongs there
- [x] [Review][Defer] Module-level _token_cache has TOCTOU race under threading [src/auth.py:37] — deferred; tool is designed for single-threaded sequential migration runs
- [x] [Review][Defer] Empty-string client_secret passes placeholder check, sent to Azure AD [src/auth.py:44] — deferred; validate_config + config review is the right gate
- [x] [Review][Defer] expires_in <= 60 disables cache (60-second buffer always fails) [src/auth.py:109] — deferred; Azure AD never returns expires_in < 60 in practice
