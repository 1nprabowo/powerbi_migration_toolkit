"""
tests/test_auth.py — Unit tests for src/auth.py
"""
import pytest
from unittest.mock import patch, MagicMock
import src.auth as auth_module
from src.auth import get_token, get_headers
from src.exceptions import AuthError


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _cfg(method="service_principal", source_secret="real-secret", target_secret="tgt-secret"):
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
            "client_secret": target_secret,
            "scope": "https://analysis.windows.net/powerbi/api/.default",
        },
    }


def _mock_token_response(token="test-access-token", expires_in=3600):
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"access_token": token, "expires_in": expires_in}
    return resp


@pytest.fixture(autouse=True)
def clear_token_cache():
    """Prevent token cache bleed between tests."""
    auth_module._token_cache.clear()
    yield
    auth_module._token_cache.clear()


# ---------------------------------------------------------------------------
# SP branch — success
# ---------------------------------------------------------------------------

class TestGetTokenSPSuccess:
    def test_returns_access_token(self):
        with patch("src.auth.requests.post", return_value=_mock_token_response("tok123")):
            token = get_token(_cfg(), tenant_key="source")
        assert token == "tok123"

    def test_posts_to_correct_url(self):
        with patch("src.auth.requests.post", return_value=_mock_token_response()) as mock_post:
            get_token(_cfg(), tenant_key="source")
        url = mock_post.call_args[0][0]
        assert url == "https://login.microsoftonline.com/src-tid/oauth2/v2.0/token"

    def test_uses_client_credentials_grant(self):
        with patch("src.auth.requests.post", return_value=_mock_token_response()) as mock_post:
            get_token(_cfg(), tenant_key="source")
        payload = mock_post.call_args[1]["data"]
        assert payload["grant_type"] == "client_credentials"

    def test_uses_correct_client_id(self):
        with patch("src.auth.requests.post", return_value=_mock_token_response()) as mock_post:
            get_token(_cfg(), tenant_key="source")
        payload = mock_post.call_args[1]["data"]
        assert payload["client_id"] == "src-cid"

    def test_target_tenant_uses_target_credentials(self):
        with patch("src.auth.requests.post", return_value=_mock_token_response("tgt-tok")) as mock_post:
            token = get_token(_cfg(), tenant_key="target")
        assert token == "tgt-tok"
        url = mock_post.call_args[0][0]
        assert "tgt-tid" in url
        payload = mock_post.call_args[1]["data"]
        assert payload["client_id"] == "tgt-cid"

    def test_default_tenant_key_is_source(self):
        with patch("src.auth.requests.post", return_value=_mock_token_response()) as mock_post:
            get_token(_cfg())
        url = mock_post.call_args[0][0]
        assert "src-tid" in url


# ---------------------------------------------------------------------------
# Token caching
# ---------------------------------------------------------------------------

class TestTokenCaching:
    def test_cache_hit_skips_second_request(self):
        with patch("src.auth.requests.post", return_value=_mock_token_response()) as mock_post:
            get_token(_cfg(), tenant_key="source")
            get_token(_cfg(), tenant_key="source")
        assert mock_post.call_count == 1

    def test_cache_isolation_source_target(self):
        with patch("src.auth.requests.post", return_value=_mock_token_response()) as mock_post:
            get_token(_cfg(), tenant_key="source")
            get_token(_cfg(), tenant_key="target")
        assert mock_post.call_count == 2

    def test_cached_token_is_returned(self):
        with patch("src.auth.requests.post", return_value=_mock_token_response("cached-tok")):
            first = get_token(_cfg(), tenant_key="source")
            second = get_token(_cfg(), tenant_key="source")
        assert first == second == "cached-tok"


# ---------------------------------------------------------------------------
# OAuth2 branch
# ---------------------------------------------------------------------------

class TestOAuth2Branch:
    def test_oauth2_raises_auth_error(self):
        with pytest.raises(AuthError) as exc_info:
            get_token(_cfg(method="oauth2"), tenant_key="source")
        assert "service_principal" in str(exc_info.value)

    def test_unknown_method_raises_auth_error(self):
        with pytest.raises(AuthError):
            get_token(_cfg(method="unknown_method"), tenant_key="source")

    def test_oauth2_error_is_auth_error_not_runtime_error(self):
        with pytest.raises(AuthError):
            get_token(_cfg(method="oauth2"))
        # Ensure RuntimeError is NOT raised
        try:
            get_token(_cfg(method="oauth2"))
        except AuthError:
            pass
        except RuntimeError:
            pytest.fail("RuntimeError should not be raised — use AuthError")


# ---------------------------------------------------------------------------
# Env var resolution
# ---------------------------------------------------------------------------

class TestEnvVarResolution:
    def test_missing_env_var_raises_auth_error(self, monkeypatch):
        monkeypatch.delenv("PBI_SOURCE_SECRET", raising=False)
        with pytest.raises(AuthError) as exc_info:
            get_token(_cfg(source_secret="YOUR_SP_SOURCE_SECRET"), tenant_key="source")
        assert "PBI_SOURCE_SECRET" in str(exc_info.value)

    def test_env_var_used_when_placeholder(self, monkeypatch):
        monkeypatch.setenv("PBI_SOURCE_SECRET", "env-resolved-secret")
        with patch("src.auth.requests.post", return_value=_mock_token_response()) as mock_post:
            get_token(_cfg(source_secret="YOUR_SP_SOURCE_SECRET"), tenant_key="source")
        payload = mock_post.call_args[1]["data"]
        assert payload["client_secret"] == "env-resolved-secret"

    def test_target_uses_pbi_target_secret(self, monkeypatch):
        monkeypatch.delenv("PBI_TARGET_SECRET", raising=False)
        with pytest.raises(AuthError) as exc_info:
            get_token(_cfg(target_secret="YOUR_SP_TARGET_SECRET"), tenant_key="target")
        assert "PBI_TARGET_SECRET" in str(exc_info.value)

    def test_real_secret_does_not_use_env_var(self, monkeypatch):
        monkeypatch.delenv("PBI_SOURCE_SECRET", raising=False)
        with patch("src.auth.requests.post", return_value=_mock_token_response()):
            # Should NOT raise — secret is not a placeholder
            get_token(_cfg(source_secret="real-secret"), tenant_key="source")


# ---------------------------------------------------------------------------
# Token endpoint failures
# ---------------------------------------------------------------------------

class TestTokenEndpointFailures:
    def _mock_error_response(self, status_code):
        resp = MagicMock()
        resp.status_code = status_code
        resp.text = f"error response {status_code}"
        return resp

    def test_401_raises_auth_error(self):
        with patch("src.auth.requests.post", return_value=self._mock_error_response(401)):
            with pytest.raises(AuthError) as exc_info:
                get_token(_cfg(), tenant_key="source")
        assert "401" in str(exc_info.value)

    def test_500_raises_auth_error(self):
        with patch("src.auth.requests.post", return_value=self._mock_error_response(500)):
            with pytest.raises(AuthError):
                get_token(_cfg(), tenant_key="source")

    def test_error_is_auth_error_not_runtime_error(self):
        with patch("src.auth.requests.post", return_value=self._mock_error_response(403)):
            try:
                get_token(_cfg(), tenant_key="source")
            except AuthError:
                pass
            except RuntimeError:
                pytest.fail("RuntimeError should not be raised — use AuthError")


# ---------------------------------------------------------------------------
# Secret safety (NFR5)
# ---------------------------------------------------------------------------

class TestSecretSafety:
    def test_client_secret_not_in_auth_error_message(self):
        resp = MagicMock()
        resp.status_code = 401
        resp.text = "unauthorized"
        with patch("src.auth.requests.post", return_value=resp):
            with pytest.raises(AuthError) as exc_info:
                get_token(_cfg(source_secret="my-super-secret"), tenant_key="source")
        assert "my-super-secret" not in str(exc_info.value)

    def test_env_secret_not_in_auth_error_message(self, monkeypatch):
        monkeypatch.setenv("PBI_SOURCE_SECRET", "env-secret-value")
        resp = MagicMock()
        resp.status_code = 401
        resp.text = "unauthorized"
        with patch("src.auth.requests.post", return_value=resp):
            with pytest.raises(AuthError) as exc_info:
                get_token(_cfg(source_secret="YOUR_SP_SOURCE_SECRET"), tenant_key="source")
        assert "env-secret-value" not in str(exc_info.value)


# ---------------------------------------------------------------------------
# get_headers
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Invalid tenant_key (P1)
# ---------------------------------------------------------------------------

class TestInvalidTenantKey:
    def test_invalid_tenant_key_raises_auth_error(self):
        with pytest.raises(AuthError) as exc_info:
            get_token(_cfg(), tenant_key="SOURCE")
        assert "tenant_key" in str(exc_info.value).lower() or "source" in str(exc_info.value).lower()

    def test_typo_tenant_key_raises_auth_error(self):
        with pytest.raises(AuthError):
            get_token(_cfg(), tenant_key="srce")

    def test_invalid_key_is_auth_error_not_key_error(self):
        try:
            get_token(_cfg(), tenant_key="bad")
        except AuthError:
            pass
        except KeyError:
            pytest.fail("KeyError should not escape — must be AuthError")


# ---------------------------------------------------------------------------
# Malformed 200 response (P2)
# ---------------------------------------------------------------------------

class TestMalformed200Response:
    def test_missing_access_token_raises_auth_error(self):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"expires_in": 3600}  # no access_token
        resp.text = '{"expires_in": 3600}'
        with patch("src.auth.requests.post", return_value=resp):
            with pytest.raises(AuthError) as exc_info:
                get_token(_cfg(), tenant_key="source")
        assert "malformed" in str(exc_info.value).lower()

    def test_invalid_json_raises_auth_error(self):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.side_effect = ValueError("No JSON object could be decoded")
        resp.text = "not json"
        with patch("src.auth.requests.post", return_value=resp):
            with pytest.raises(AuthError) as exc_info:
                get_token(_cfg(), tenant_key="source")
        assert "malformed" in str(exc_info.value).lower()

    def test_malformed_error_is_auth_error_not_key_error(self):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {}
        resp.text = "{}"
        with patch("src.auth.requests.post", return_value=resp):
            try:
                get_token(_cfg(), tenant_key="source")
            except AuthError:
                pass
            except KeyError:
                pytest.fail("KeyError must not escape — must be AuthError")


class TestGetHeaders:
    def test_returns_authorization_header(self):
        with patch("src.auth.requests.post", return_value=_mock_token_response("hdr-tok")):
            headers = get_headers(_cfg(), tenant_key="source")
        assert headers["Authorization"] == "Bearer hdr-tok"

    def test_returns_content_type_header(self):
        with patch("src.auth.requests.post", return_value=_mock_token_response()):
            headers = get_headers(_cfg(), tenant_key="source")
        assert headers["Content-Type"] == "application/json"

    def test_default_tenant_key_is_source(self):
        with patch("src.auth.requests.post", return_value=_mock_token_response()) as mock_post:
            get_headers(_cfg())
        url = mock_post.call_args[0][0]
        assert "src-tid" in url
