"""
tests/test_exceptions.py — Unit tests for src/exceptions.py
"""
import pytest
from src.exceptions import MigrationError, ConfigError, AuthError, ApiError


class TestExceptionHierarchy:
    def test_migration_error_is_exception(self):
        assert issubclass(MigrationError, Exception)

    def test_config_error_is_migration_error(self):
        assert issubclass(ConfigError, MigrationError)

    def test_auth_error_is_migration_error(self):
        assert issubclass(AuthError, MigrationError)

    def test_api_error_is_migration_error(self):
        assert issubclass(ApiError, MigrationError)


class TestExceptionInstantiation:
    def test_migration_error_message(self):
        exc = MigrationError("base error")
        assert str(exc) == "base error"

    def test_config_error_message(self):
        exc = ConfigError("Missing required key 'source.tenant_id'. Add to config/config.yaml.")
        assert "source.tenant_id" in str(exc)

    def test_auth_error_message(self):
        exc = AuthError("Token request failed [401]. Verify SP credentials.")
        assert "401" in str(exc)

    def test_api_error_message(self):
        exc = ApiError("API call failed [404]: /groups/abc not found.")
        assert "404" in str(exc)


class TestExceptionRaisability:
    def test_raise_config_error(self):
        with pytest.raises(ConfigError):
            raise ConfigError("config missing")

    def test_raise_auth_error(self):
        with pytest.raises(AuthError):
            raise AuthError("auth failed")

    def test_raise_api_error(self):
        with pytest.raises(ApiError):
            raise ApiError("api failed")

    def test_config_error_caught_as_migration_error(self):
        with pytest.raises(MigrationError):
            raise ConfigError("can be caught as MigrationError")

    def test_auth_error_caught_as_migration_error(self):
        with pytest.raises(MigrationError):
            raise AuthError("can be caught as MigrationError")

    def test_api_error_caught_as_migration_error(self):
        with pytest.raises(MigrationError):
            raise ApiError("can be caught as MigrationError")

    @pytest.mark.parametrize("exc_class", [MigrationError, ConfigError, AuthError, ApiError])
    def test_all_caught_as_exception(self, exc_class):
        with pytest.raises(Exception):
            raise exc_class("catches as base Exception")
