import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from authglow.core.cache import api_key_cache
from authglow.core.datetime import utcnow
from authglow.models.api_key import APIKeyCreate, APIKeyCreateResponse, APIKeyUpdate
from authglow.services.api_key import APIKeyLockedException, _enforce_scope_subset


def _grant_admin_role(user_id: str) -> None:
    """Assign the Authglow Administrator role in the per-test RBAC store.

    Admin gating is RBAC-driven (role check, not OAuth scopes), so
    admin-path tests must write the assignment for the caller.
    """
    import asyncio

    from authglow.services.rbac import RBACService

    rbac = RBACService()
    role_id = asyncio.run(rbac.ensure_admin_role())
    asyncio.run(
        rbac.assign_role_to_user_idempotent(user_id=user_id, role_id=role_id, actor_id=user_id)
    )


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


class TestAPIKeyCreateModel:
    def test_user_email_field_accepted(self):
        """APIKeyCreate model accepts optional user_email field."""
        key_data = APIKeyCreate(
            name="Test Key", scopes=["read"], never_expires=True, user_email="target@example.com"
        )
        assert key_data.user_email == "target@example.com"

    def test_user_email_field_defaults_none(self):
        """APIKeyCreate model defaults user_email to None."""
        key_data = APIKeyCreate(name="Test Key", scopes=["read"], never_expires=True)
        assert key_data.user_email is None

    def test_user_email_field_exceeds_max_length(self):
        """APIKeyCreate rejects user_email over 254 chars."""
        long_email = "a" * 250 + "@example.com"
        with pytest.raises(Exception):
            APIKeyCreate(
                name="Test Key", scopes=["read"], user_email=long_email, never_expires=True
            )


class TestAPIKeyLifecycle:
    def test_create_api_key(self, api_key_service):
        key_data = APIKeyCreate(name="Test Key", scopes=["read"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-api-1", key_data=key_data, created_by="admin-1"
            )
        )
        assert api_key is not None
        assert api_key.name == "Test Key"
        assert api_key.key_prefix == plaintext[:12]
        assert api_key.is_active is True
        assert plaintext.startswith("ak_")

    def test_validate_api_key(self, api_key_service):
        key_data = APIKeyCreate(name="Validate Key", scopes=["read", "write"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-api-2", key_data=key_data, created_by="admin-1"
            )
        )
        validated = _run(api_key_service.validate_key(plaintext))
        assert validated is not None
        assert validated.key_id == api_key.key_id

    def test_validate_api_key_wrong_key(self, api_key_service):
        key_data = APIKeyCreate(name="Wrong Key Test", scopes=["read"], never_expires=True)
        _run(
            api_key_service.create_key(
                user_id="user-api-3", key_data=key_data, created_by="admin-1"
            )
        )
        validated = _run(api_key_service.validate_key("ak_wrongkey1234567890123456789"))
        assert validated is None

    def test_revoke_api_key(self, api_key_service):
        key_data = APIKeyCreate(name="Revoke Key", scopes=["read"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-api-4", key_data=key_data, created_by="admin-1"
            )
        )
        revoked = _run(api_key_service.revoke_key(api_key.key_id, "admin-1"))
        assert revoked is True
        validated = _run(api_key_service.validate_key(plaintext))
        assert validated is None

    def test_api_key_prefix_format(self, api_key_service):
        key_data = APIKeyCreate(name="Prefix Key", scopes=["read"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-api-5", key_data=key_data, created_by="admin-1"
            )
        )
        assert plaintext.startswith("ak_")
        assert len(plaintext) > 20
        assert len(api_key.key_prefix) == 12


class TestAPIKeyPrefixIndex:
    def test_create_key_writes_prefix_index(self, api_key_service):
        key_data = APIKeyCreate(name="Index Key", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-idx-1", key_data=key_data, created_by="admin-1"
            )
        )
        prefix = api_key.key_prefix
        index_ids = _run(api_key_service._repo.load_prefix_index(prefix))
        assert api_key.key_id in index_ids

    def test_validate_uses_prefix_index_only(self, api_key_service):
        key_data = APIKeyCreate(name="Prefix Lookup", scopes=["read"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-idx-2", key_data=key_data, created_by="admin-1"
            )
        )
        validated = _run(api_key_service.validate_key(plaintext))
        assert validated is not None
        assert validated.key_id == api_key.key_id
        prefix = plaintext[:12]
        index_ids = _run(api_key_service._repo.load_prefix_index(prefix))
        assert api_key.key_id in index_ids

    def test_validate_invalid_prefix_returns_none_quickly(self, api_key_service):
        key_data = APIKeyCreate(name="Quick Reject", scopes=["read"], never_expires=True)
        _run(
            api_key_service.create_key(
                user_id="user-idx-3", key_data=key_data, created_by="admin-1"
            )
        )
        fake_key = "ak_nonexistent_prefix_that_is_12c"
        index_ids = _run(api_key_service._repo.load_prefix_index(fake_key[:12]))
        assert index_ids == []
        validated = _run(api_key_service.validate_key(fake_key))
        assert validated is None

    def test_delete_key_removes_from_prefix_index(self, api_key_service):
        key_data = APIKeyCreate(name="Delete Index", scopes=["read"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-idx-4", key_data=key_data, created_by="admin-1"
            )
        )
        prefix = api_key.key_prefix
        assert api_key.key_id in _run(api_key_service._repo.load_prefix_index(prefix))

        deleted = _run(api_key_service.delete_key(api_key.key_id))
        assert deleted is True
        assert _run(api_key_service._repo.load_prefix_index(prefix)) == []

        validated = _run(api_key_service.validate_key(plaintext))
        assert validated is None

    def test_rotate_key_returns_new_plaintext_and_keeps_identity(self, api_key_service):
        """rotate_key returns a new plaintext; the same key_id can
        validate the new plaintext but not the old one."""
        key_data = APIKeyCreate(name="Rotate Index", scopes=["read"], never_expires=True)
        api_key, old_plaintext = _run(
            api_key_service.create_key(
                user_id="user-rot-1", key_data=key_data, created_by="admin-1"
            )
        )
        original_prefix = api_key.key_prefix
        original_hash = api_key.key_hash

        rotated, new_plaintext = _run(api_key_service.rotate_key(api_key.key_id))
        assert rotated is not None
        assert new_plaintext is not None
        assert new_plaintext != old_plaintext

        # Identity preserved
        assert rotated.key_id == api_key.key_id
        assert rotated.user_id == api_key.user_id
        assert rotated.name == api_key.name
        assert rotated.scopes == api_key.scopes
        # Prefix rotated and bcrypt hash rotated
        assert rotated.key_prefix != original_prefix
        assert rotated.key_hash != original_hash
        assert rotated.key_prefix in new_plaintext
        # New plaintext validates
        validated = _run(api_key_service.validate_key(new_plaintext))
        assert validated is not None
        assert validated.key_id == api_key.key_id
        # Old plaintext no longer validates
        assert _run(api_key_service.validate_key(old_plaintext)) is None

    def test_rotate_key_resets_brute_force_lockout(self, api_key_service):
        """After rotation, the new credential has a clean counter."""
        key_data = APIKeyCreate(name="Rotate Lockout", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-rot-2", key_data=key_data, created_by="admin-1"
            )
        )

        # Manually lock the key (simulate a brute-force scenario)
        async def _lock():
            api_key.failed_validation_attempts = 5
            api_key.locked_until = utcnow() + timedelta(hours=1)
            await api_key_service._repo.update(api_key)
            await api_key_cache.delete(api_key.key_id)

        _run(_lock())

        rotated, _ = _run(api_key_service.rotate_key(api_key.key_id))
        assert rotated is not None
        assert rotated.failed_validation_attempts == 0
        assert rotated.locked_until is None

    def test_rotate_key_resurrects_revoked_key(self, api_key_service):
        """Rotating a revoked key brings it back to active=True and
        clears ``revoked_at``."""

        key_data = APIKeyCreate(name="Rotate Revived", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-rot-3", key_data=key_data, created_by="admin-1"
            )
        )

        async def _revoke():
            ok = await api_key_service.revoke_key(api_key.key_id, revoked_by="admin-1")
            assert ok is True

        _run(_revoke())

        rotated, _ = _run(api_key_service.rotate_key(api_key.key_id))
        assert rotated is not None
        assert rotated.is_active is True
        assert rotated.revoked_at is None
        assert rotated.revoked_by is None

    def test_rotate_key_unknown_id_returns_none(self, api_key_service):
        result = _run(api_key_service.rotate_key("no-such-key-id-zzz"))
        assert result is None

    def test_validate_expired_key_returns_none(self, api_key_service):
        key_data = APIKeyCreate(
            name="Expired Key", scopes=["read"], expires_in_days=1, never_expires=False
        )
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-api-exp", key_data=key_data, created_by="admin-1"
            )
        )
        api_key.expires_at = utcnow() - timedelta(days=2)

        _run(api_key_service._repo.update(api_key))

        validated = _run(api_key_service.validate_key(plaintext))
        assert validated is None

    def test_prefix_index_handles_prefix_collision(self, api_key_service):
        key_data_a = APIKeyCreate(name="Collision A", scopes=["read"], never_expires=True)
        key_data_b = APIKeyCreate(name="Collision B", scopes=["read"], never_expires=True)
        api_a, _ = _run(
            api_key_service.create_key(
                user_id="user-col-1", key_data=key_data_a, created_by="admin-1"
            )
        )
        api_b, _ = _run(
            api_key_service.create_key(
                user_id="user-col-2", key_data=key_data_b, created_by="admin-1"
            )
        )
        assert api_a.key_prefix != api_b.key_prefix, (
            "Collision extremely unlikely with 12-char prefix from token_urlsafe"
        )
        prefix_a_ids = _run(api_key_service._repo.load_prefix_index(api_a.key_prefix))
        assert api_a.key_id in prefix_a_ids
        assert api_b.key_id not in prefix_a_ids


class TestAPIKeyIPRestrictions:
    def test_track_usage_with_ip_restriction(self, api_key_service):
        key_data = APIKeyCreate(
            name="IP Restricted Key",
            scopes=["read"],
            never_expires=True,
            allowed_ips=["192.168.1.100"],
        )
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-api-ip", key_data=key_data, created_by="admin-1"
            )
        )
        result = _run(api_key_service.track_usage(api_key.key_id, ip_address="192.168.1.100"))
        assert result is True

    def test_track_usage_blocked_ip(self, api_key_service):
        key_data = APIKeyCreate(
            name="IP Blocked Key",
            scopes=["read"],
            never_expires=True,
            allowed_ips=["192.168.1.100"],
        )
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-api-ip2", key_data=key_data, created_by="admin-1"
            )
        )
        result = _run(api_key_service.track_usage(api_key.key_id, ip_address="10.0.0.1"))
        assert result is False


class TestAPIKeyBruteForceLockout:
    def test_record_failed_validation_increments_counter(self, api_key_service):
        key_data = APIKeyCreate(name="Lockout Key", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-lock-1", key_data=key_data, created_by="admin-1"
            )
        )
        _run(api_key_service.record_failed_validation(api_key.key_id))
        key = _run(api_key_service.get_key(api_key.key_id))
        assert key.failed_validation_attempts == 1

    def test_key_locked_after_max_attempts(self, api_key_service):
        key_data = APIKeyCreate(name="Lockout Max", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-lock-2", key_data=key_data, created_by="admin-1"
            )
        )
        for _ in range(5):
            _run(api_key_service.record_failed_validation(api_key.key_id))
        key = _run(api_key_service.get_key(api_key.key_id))
        assert key.failed_validation_attempts == 5
        assert key.locked_until is not None
        assert _run(api_key_service.is_key_locked(api_key.key_id)) is True

    def test_key_not_locked_below_threshold(self, api_key_service):
        key_data = APIKeyCreate(name="Lockout Below", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-lock-3", key_data=key_data, created_by="admin-1"
            )
        )
        for _ in range(4):
            _run(api_key_service.record_failed_validation(api_key.key_id))
        key = _run(api_key_service.get_key(api_key.key_id))
        assert key.failed_validation_attempts == 4
        assert key.locked_until is None
        assert _run(api_key_service.is_key_locked(api_key.key_id)) is False

    def test_is_key_locked_auto_unlock_on_expiry(self, api_key_service):
        key_data = APIKeyCreate(name="Auto Unlock", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-lock-4", key_data=key_data, created_by="admin-1"
            )
        )
        api_key.failed_validation_attempts = 5
        api_key.locked_until = utcnow() - timedelta(minutes=1)
        _run(api_key_service._repo.update(api_key))
        assert _run(api_key_service.is_key_locked(api_key.key_id)) is False
        key = _run(api_key_service.get_key(api_key.key_id))
        assert key.locked_until is None
        assert key.failed_validation_attempts == 0

    def test_reset_failed_validations_clears_lock(self, api_key_service):
        key_data = APIKeyCreate(name="Reset Lock", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-lock-5", key_data=key_data, created_by="admin-1"
            )
        )
        for _ in range(5):
            _run(api_key_service.record_failed_validation(api_key.key_id))
        assert _run(api_key_service.is_key_locked(api_key.key_id)) is True
        _run(api_key_service.reset_failed_validations(api_key.key_id))
        key = _run(api_key_service.get_key(api_key.key_id))
        assert key.failed_validation_attempts == 0
        assert key.locked_until is None
        assert _run(api_key_service.is_key_locked(api_key.key_id)) is False

    def test_validate_key_records_failed_and_locks(self, api_key_service):
        key_data = APIKeyCreate(name="Validate Lock", scopes=["read"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-lock-6", key_data=key_data, created_by="admin-1"
            )
        )
        wrong_key = plaintext[:-4] + "xxxx"
        for _ in range(5):
            result = _run(api_key_service.validate_key(wrong_key))
            assert result is None
        key = _run(api_key_service.get_key(api_key.key_id))
        assert key.failed_validation_attempts == 5
        assert key.locked_until is not None

    def test_validate_key_raises_locked_exception(self, api_key_service):
        from authglow.services.api_key import APIKeyLockedException

        key_data = APIKeyCreate(name="Raise Locked", scopes=["read"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-lock-7", key_data=key_data, created_by="admin-1"
            )
        )
        wrong_key = plaintext[:-4] + "xxxx"
        for _ in range(5):
            _run(api_key_service.validate_key(wrong_key))
        with pytest.raises(APIKeyLockedException) as exc_info:
            _run(api_key_service.validate_key(wrong_key))
        assert exc_info.value.key_id == api_key.key_id

    def test_validate_key_resets_on_success(self, api_key_service):
        key_data = APIKeyCreate(name="Reset On Success", scopes=["read"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-lock-8", key_data=key_data, created_by="admin-1"
            )
        )
        wrong_key = plaintext[:-4] + "xxxx"
        for _ in range(3):
            _run(api_key_service.validate_key(wrong_key))
        key = _run(api_key_service.get_key(api_key.key_id))
        assert key.failed_validation_attempts == 3
        validated = _run(api_key_service.validate_key(plaintext))
        assert validated is not None
        key = _run(api_key_service.get_key(api_key.key_id))
        assert key.failed_validation_attempts == 0
        assert key.locked_until is None

    def test_validate_key_invalid_prefix_no_crash(self, api_key_service):
        fake_key = "ak_nonexistent_prefix_that_is_12c"
        result = _run(api_key_service.validate_key(fake_key))
        assert result is None

    def test_validate_key_real_prefix_wrong_bcrypt(self, api_key_service):
        key_data = APIKeyCreate(name="Wrong Bcrypt", scopes=["read"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-lock-9", key_data=key_data, created_by="admin-1"
            )
        )
        key = _run(api_key_service.get_key(api_key.key_id))
        assert key.failed_validation_attempts == 0
        wrong_key = plaintext[:-4] + "xxxx"
        result = _run(api_key_service.validate_key(wrong_key))
        assert result is None
        key = _run(api_key_service.get_key(api_key.key_id))
        assert key.failed_validation_attempts == 1

    def test_locked_key_auto_unlock_allows_retry(self, api_key_service):
        key_data = APIKeyCreate(name="Auto Retry", scopes=["read"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-lock-10", key_data=key_data, created_by="admin-1"
            )
        )
        api_key.failed_validation_attempts = 5
        api_key.locked_until = utcnow() - timedelta(minutes=1)
        _run(api_key_service._repo.update(api_key))
        validated = _run(api_key_service.validate_key(plaintext))
        assert validated is not None
        assert validated.key_id == api_key.key_id


class TestAdminCreatesKeyForOtherUser:
    """Admin can pass user_email to create an API key for another user."""

    def test_admin_creates_key_for_other_user(self, test_settings):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from authglow.api.api_key import router
        from authglow.api.oauth_shared import (
            get_api_key_service,
            get_audit_service,
            get_current_user,
        )
        from authglow.models.user import User
        from authglow.services.password import hash_password

        admin_user = User(
            id="admin-test-1",
            email="admin@authglow.io",
            hashed_password=hash_password("NotUsed123!"),
            is_active=True,
            scopes=["read", "write"],
        )
        _grant_admin_role("admin-test-1")
        target_user = User(
            id="target-user-1",
            email="target@example.com",
            hashed_password=hash_password("NotUsed123!"),
            is_active=True,
            scopes=["read"],
        )

        app = FastAPI()
        app.include_router(router)

        async def override_get_current_user():
            return admin_user

        app.dependency_overrides[get_current_user] = override_get_current_user

        async def override_get_api_key_service():
            from datetime import timezone

            svc = AsyncMock()
            created_key = MagicMock()
            created_key.key_id = "key-created-001"
            created_key.name = "Admin-Created Key"
            created_key.scopes = ["read"]
            created_key.model_dump.return_value = {
                "key_id": "key-created-001",
                "user_id": "target-user-1",
                "name": "Admin-Created Key",
                "description": None,
                "scopes": ["read"],
                "key_prefix": "ak_test12",
                "key_hash": "hash",
                "is_active": True,
                "never_expires": True,
                "expires_at": None,
                "last_used_at": None,
                "total_requests": 0,
                "created_at": datetime(2026, 6, 4, tzinfo=timezone.utc),
                "created_by": "admin-test-1",
                "allowed_ips": [],
            }
            svc.create_key = AsyncMock(return_value=(created_key, "ak_admincreated123456789"))
            return svc

        app.dependency_overrides[get_api_key_service] = override_get_api_key_service

        async def override_get_audit_service():
            svc = AsyncMock()
            svc.log_event = AsyncMock()
            return svc

        app.dependency_overrides[get_audit_service] = override_get_audit_service

        with patch("authglow.services.user.UserService.get_user_by_email") as mock_lookup:
            mock_lookup.return_value = target_user

            client = TestClient(app)
            response = client.post(
                "/api/keys",
                json={
                    "name": "Admin-Created Key",
                    "scopes": ["read"],
                    "never_expires": True,
                    "user_email": "target@example.com",
                },
            )

        assert response.status_code == 201, response.text
        body = response.json()
        assert body["user_id"] == "target-user-1"
        assert "api_key" in body

    def test_non_admin_cannot_specify_user_email(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from authglow.api.api_key import router
        from authglow.api.oauth_shared import (
            get_api_key_service,
            get_audit_service,
            get_current_user,
        )
        from authglow.models.user import User
        from authglow.services.password import hash_password

        regular_user = User(
            id="regular-user-1",
            email="regular@authglow.io",
            hashed_password=hash_password("NotUsed123!"),
            is_active=True,
            scopes=["read"],
        )

        app = FastAPI()
        app.include_router(router)

        async def override_get_current_user():
            return regular_user

        app.dependency_overrides[get_current_user] = override_get_current_user

        async def override_get_api_key_service():
            return AsyncMock()

        app.dependency_overrides[get_api_key_service] = override_get_api_key_service

        async def override_get_audit_service():
            svc = AsyncMock()
            svc.log_event = AsyncMock()
            return svc

        app.dependency_overrides[get_audit_service] = override_get_audit_service

        client = TestClient(app)
        response = client.post(
            "/api/keys",
            json={
                "name": "Unauthorized Key",
                "scopes": ["read"],
                "never_expires": True,
                "user_email": "target@example.com",
            },
        )

        assert response.status_code == 403
        assert "users.manage" in response.json()["detail"]

    def test_admin_gets_404_for_unknown_user_email(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from authglow.api.api_key import router
        from authglow.api.oauth_shared import (
            get_api_key_service,
            get_audit_service,
            get_current_user,
        )
        from authglow.models.user import User
        from authglow.services.password import hash_password

        admin_user = User(
            id="admin-test-2",
            email="admin@authglow.io",
            hashed_password=hash_password("NotUsed123!"),
            is_active=True,
            scopes=["read", "write"],
        )
        _grant_admin_role("admin-test-2")

        app = FastAPI()
        app.include_router(router)

        async def override_get_current_user():
            return admin_user

        app.dependency_overrides[get_current_user] = override_get_current_user

        async def override_get_api_key_service():
            return AsyncMock()

        app.dependency_overrides[get_api_key_service] = override_get_api_key_service

        async def override_get_audit_service():
            svc = AsyncMock()
            svc.log_event = AsyncMock()
            return svc

        app.dependency_overrides[get_audit_service] = override_get_audit_service

        with patch("authglow.services.user.UserService.get_user_by_email") as mock_lookup:
            mock_lookup.return_value = None

            client = TestClient(app)
            response = client.post(
                "/api/keys",
                json={
                    "name": "Missing User Key",
                    "scopes": ["read"],
                    "never_expires": True,
                    "user_email": "nobody@example.com",
                },
            )

        assert response.status_code == 404
        assert "nobody@example.com" in response.json()["detail"]

    def test_user_creates_key_for_self_without_email(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from authglow.api.api_key import router
        from authglow.api.oauth_shared import (
            get_api_key_service,
            get_audit_service,
            get_current_user,
        )
        from authglow.models.user import User
        from authglow.services.password import hash_password

        regular_user = User(
            id="regular-user-2",
            email="regular@authglow.io",
            hashed_password=hash_password("NotUsed123!"),
            is_active=True,
            scopes=["read"],
        )

        app = FastAPI()
        app.include_router(router)

        async def override_get_current_user():
            return regular_user

        app.dependency_overrides[get_current_user] = override_get_current_user

        async def override_get_api_key_service():
            from datetime import timezone

            svc = AsyncMock()
            created_key = MagicMock()
            created_key.key_id = "self-key-001"
            created_key.name = "Self Key"
            created_key.scopes = ["read"]
            created_key.model_dump.return_value = {
                "key_id": "self-key-001",
                "user_id": "regular-user-2",
                "name": "Self Key",
                "description": None,
                "scopes": ["read"],
                "key_prefix": "ak_self12",
                "key_hash": "hash",
                "is_active": True,
                "never_expires": True,
                "expires_at": None,
                "last_used_at": None,
                "total_requests": 0,
                "created_at": datetime(2026, 6, 4, tzinfo=timezone.utc),
                "created_by": "regular-user-2",
                "allowed_ips": [],
            }
            svc.create_key = AsyncMock(return_value=(created_key, "ak_selfservice123456789"))
            return svc

        app.dependency_overrides[get_api_key_service] = override_get_api_key_service

        async def override_get_audit_service():
            svc = AsyncMock()
            svc.log_event = AsyncMock()
            return svc

        app.dependency_overrides[get_audit_service] = override_get_audit_service

        client = TestClient(app)
        response = client.post(
            "/api/keys",
            json={
                "name": "Self Key",
                "scopes": ["read"],
                "never_expires": True,
            },
        )

        assert response.status_code == 201, response.text
        body = response.json()
        assert body["user_id"] == "regular-user-2"


class TestEnforceScopeSubset:
    def test_admin_bypasses_filter(self):
        result = _enforce_scope_subset(["admin", "read"], ["read"], is_admin=True)
        assert result == ["admin", "read"]

    def test_non_admin_filtered_to_subset(self):
        result = _enforce_scope_subset(["admin", "read"], ["read"], is_admin=False)
        assert result == ["read"]

    def test_non_admin_no_overlap_returns_empty(self):
        result = _enforce_scope_subset(["admin", "delete"], ["read"], is_admin=False)
        assert result == []

    def test_none_caller_scopes_returns_empty_for_non_admin(self):
        result = _enforce_scope_subset(["admin", "read"], None, is_admin=False)
        assert result == []

    def test_admin_with_none_caller_scopes_returns_all(self):
        result = _enforce_scope_subset(["admin", "read"], None, is_admin=True)
        assert result == ["admin", "read"]

    def test_preserves_requested_order_for_non_admin(self):
        result = _enforce_scope_subset(
            ["write", "admin", "read"], ["read", "write"], is_admin=False
        )
        assert result == ["write", "read"]


class TestCreateKeyScopeFilter:
    def test_non_admin_create_with_unauthorized_scope_filtered(self, api_key_service):
        key_data = APIKeyCreate(name="BOPLA Create", scopes=["export", "read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-bopla-c-1",
                key_data=key_data,
                created_by="user-bopla-c-1",
                caller_scopes=["read"],
                is_admin=False,
            )
        )
        assert api_key.scopes == ["read"]

    def test_admin_create_passes_all_scopes(self, api_key_service):
        key_data = APIKeyCreate(name="Admin Create", scopes=["export", "read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-bopla-c-2",
                key_data=key_data,
                created_by="admin-1",
                caller_scopes=["read", "export"],
                is_admin=True,
            )
        )
        assert sorted(api_key.scopes) == sorted(["export", "read"])

    def test_create_without_caller_scopes_keeps_legacy_behavior(self, api_key_service):
        key_data = APIKeyCreate(name="Legacy Create", scopes=["export", "read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-bopla-c-3",
                key_data=key_data,
                created_by="user-bopla-c-3",
            )
        )
        assert sorted(api_key.scopes) == sorted(["export", "read"])

    def test_create_non_admin_no_overlap_creates_empty_scopes(self, api_key_service):
        key_data = APIKeyCreate(name="Empty Scopes", scopes=["export"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-bopla-c-4",
                key_data=key_data,
                created_by="user-bopla-c-4",
                caller_scopes=["read"],
                is_admin=False,
            )
        )
        assert api_key.scopes == []


class TestUpdateKeyScopeFilter:
    def test_non_admin_update_with_unauthorized_scope_filtered(self, api_key_service):
        key_data = APIKeyCreate(name="BOPLA Update", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-bopla-u-1", key_data=key_data, created_by="user-bopla-u-1"
            )
        )
        updated = _run(
            api_key_service.update_key(
                api_key.key_id,
                {"scopes": ["admin", "read"]},
                caller_scopes=["read"],
                is_admin=False,
            )
        )
        assert updated is not None
        assert updated.scopes == ["read"]

    def test_admin_update_can_elevate_scopes(self, api_key_service):
        key_data = APIKeyCreate(name="Admin Update", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-bopla-u-2", key_data=key_data, created_by="user-bopla-u-2"
            )
        )
        updated = _run(
            api_key_service.update_key(
                api_key.key_id,
                {"scopes": ["admin", "read"]},
                caller_scopes=["read", "export"],
                is_admin=True,
            )
        )
        assert sorted(updated.scopes) == sorted(["admin", "read"])

    def test_update_other_fields_still_works(self, api_key_service):
        key_data = APIKeyCreate(name="Other Fields", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-bopla-u-3", key_data=key_data, created_by="user-bopla-u-3"
            )
        )
        updated = _run(
            api_key_service.update_key(
                api_key.key_id,
                {"name": "Renamed", "is_active": False},
                caller_scopes=["read"],
                is_admin=False,
            )
        )
        assert updated.name == "Renamed"
        assert updated.is_active is False

    def test_update_without_caller_scopes_keeps_legacy_behavior(self, api_key_service):
        key_data = APIKeyCreate(name="Legacy Update", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-bopla-u-4", key_data=key_data, created_by="user-bopla-u-4"
            )
        )
        updated = _run(api_key_service.update_key(api_key.key_id, {"scopes": ["admin", "read"]}))
        assert sorted(updated.scopes) == sorted(["admin", "read"])


class TestValidateAndTrack:
    def test_validate_and_track_success(self, api_key_service):
        key_data = APIKeyCreate(name="VAT Success", scopes=["read"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-vat-1", key_data=key_data, created_by="user-vat-1"
            )
        )
        result = _run(
            api_key_service.validate_and_track(plaintext, ip_address="10.0.0.1", user_agent="ua")
        )
        assert result is not None
        assert result.key_id == api_key.key_id
        assert result.last_used_ip == "10.0.0.1"
        assert result.last_used_ua == "ua"
        assert result.total_requests == 1

    def test_validate_and_track_records_ip_and_ua(self, api_key_service):
        key_data = APIKeyCreate(name="VAT Tracking", scopes=["read"], never_expires=True)
        _, plaintext = _run(
            api_key_service.create_key(
                user_id="user-vat-2", key_data=key_data, created_by="user-vat-2"
            )
        )
        _run(
            api_key_service.validate_and_track(
                plaintext, ip_address="203.0.113.5", user_agent="Mozilla/5.0"
            )
        )
        result = _run(api_key_service.validate_and_track(plaintext, ip_address="203.0.113.5"))
        assert result.last_used_ip == "203.0.113.5"
        assert result.last_used_ua == "Mozilla/5.0"
        assert result.total_requests == 2

    def test_validate_and_track_wrong_key_returns_none(self, api_key_service):
        key_data = APIKeyCreate(name="VAT Wrong", scopes=["read"], never_expires=True)
        _run(
            api_key_service.create_key(
                user_id="user-vat-3", key_data=key_data, created_by="user-vat-3"
            )
        )
        result = _run(
            api_key_service.validate_and_track(
                "ak_wrongkey1234567890123456789", ip_address="10.0.0.1"
            )
        )
        assert result is None

    def test_validate_and_track_revoked_returns_none(self, api_key_service):
        key_data = APIKeyCreate(name="VAT Revoked", scopes=["read"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-vat-4", key_data=key_data, created_by="user-vat-4"
            )
        )
        _run(api_key_service.revoke_key(api_key.key_id, "user-vat-4"))
        result = _run(api_key_service.validate_and_track(plaintext, ip_address="10.0.0.1"))
        assert result is None

    def test_validate_and_track_locked_raises_exception(self, api_key_service):
        key_data = APIKeyCreate(name="VAT Locked", scopes=["read"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-vat-5", key_data=key_data, created_by="user-vat-5"
            )
        )
        wrong_key = plaintext[:-4] + "xxxx"
        for _ in range(5):
            _run(api_key_service.validate_and_track(wrong_key, ip_address="10.0.0.1"))
        with pytest.raises(APIKeyLockedException):
            _run(api_key_service.validate_and_track(wrong_key, ip_address="10.0.0.1"))

    def test_validate_and_track_resets_on_success(self, api_key_service):
        key_data = APIKeyCreate(name="VAT Reset", scopes=["read"], never_expires=True)
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-vat-6", key_data=key_data, created_by="user-vat-6"
            )
        )
        wrong_key = plaintext[:-4] + "xxxx"
        for _ in range(3):
            _run(api_key_service.validate_and_track(wrong_key, ip_address="10.0.0.1"))
        result = _run(api_key_service.validate_and_track(plaintext, ip_address="10.0.0.1"))
        assert result is not None
        assert result.failed_validation_attempts == 0
        assert result.locked_until is None


class TestValidateAndTrackIPEnforcement:
    def test_allowlisted_ip_passes(self, api_key_service):
        key_data = APIKeyCreate(
            name="IP Allowed",
            scopes=["read"],
            never_expires=True,
            allowed_ips=["203.0.113.5"],
        )
        _, plaintext = _run(
            api_key_service.create_key(
                user_id="user-ip-vat-1", key_data=key_data, created_by="user-ip-vat-1"
            )
        )
        result = _run(api_key_service.validate_and_track(plaintext, ip_address="203.0.113.5"))
        assert result is not None
        assert result.key_prefix == plaintext[:12]

    def test_non_allowlisted_ip_rejected(self, api_key_service):
        key_data = APIKeyCreate(
            name="IP Blocked",
            scopes=["read"],
            never_expires=True,
            allowed_ips=["203.0.113.5"],
        )
        _, plaintext = _run(
            api_key_service.create_key(
                user_id="user-ip-vat-2", key_data=key_data, created_by="user-ip-vat-2"
            )
        )
        result = _run(api_key_service.validate_and_track(plaintext, ip_address="198.51.100.7"))
        assert result is None

    def test_no_allowlist_accepts_any_ip(self, api_key_service):
        key_data = APIKeyCreate(name="No IP Rule", scopes=["read"], never_expires=True)
        _, plaintext = _run(
            api_key_service.create_key(
                user_id="user-ip-vat-3", key_data=key_data, created_by="user-ip-vat-3"
            )
        )
        result = _run(api_key_service.validate_and_track(plaintext, ip_address="198.51.100.7"))
        assert result is not None

    def test_allowlist_with_no_ip_argument_rejected(self, api_key_service):
        key_data = APIKeyCreate(
            name="IP Required",
            scopes=["read"],
            never_expires=True,
            allowed_ips=["203.0.113.5"],
        )
        _, plaintext = _run(
            api_key_service.create_key(
                user_id="user-ip-vat-4", key_data=key_data, created_by="user-ip-vat-4"
            )
        )
        result = _run(api_key_service.validate_and_track(plaintext, ip_address=None))
        assert result is None

    def test_allowlist_enforcement_does_not_increment_failed_counter(self, api_key_service):
        key_data = APIKeyCreate(
            name="IP Counter",
            scopes=["read"],
            never_expires=True,
            allowed_ips=["203.0.113.5"],
        )
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-ip-vat-5", key_data=key_data, created_by="user-ip-vat-5"
            )
        )
        for _ in range(3):
            _run(api_key_service.validate_and_track(plaintext, ip_address="198.51.100.7"))
        stored = _run(api_key_service.get_key(api_key.key_id))
        assert stored.failed_validation_attempts == 0
        assert stored.locked_until is None


class TestAPIKeyCreateResponse:
    def test_response_with_no_filtered_scopes(self):
        resp = APIKeyCreateResponse(
            key_id="k1",
            user_id="u1",
            name="Test",
            description=None,
            key_prefix="ak_abc12345",
            key_hash="hash",
            scopes=["read"],
            is_active=True,
            expires_at=None,
            never_expires=True,
            last_used_at=None,
            total_requests=0,
            created_at=datetime(2026, 1, 1),
            allowed_ips=[],
            api_key="ak_plaintext",
            requested_scopes=["read"],
            granted_scopes=["read"],
            filtered_scopes=[],
        )
        assert resp.requested_scopes == ["read"]
        assert resp.granted_scopes == ["read"]
        assert resp.filtered_scopes == []
        assert resp.api_key == "ak_plaintext"

    def test_response_with_filtered_scopes(self):
        resp = APIKeyCreateResponse(
            key_id="k2",
            user_id="u2",
            name="Filtered",
            description=None,
            key_prefix="ak_xyz67890",
            key_hash="hash",
            scopes=["read"],
            is_active=True,
            expires_at=None,
            never_expires=True,
            last_used_at=None,
            total_requests=0,
            created_at=datetime(2026, 1, 1),
            allowed_ips=[],
            api_key="ak_plaintext",
            requested_scopes=["admin", "read", "write"],
            granted_scopes=["read"],
            filtered_scopes=["admin", "write"],
        )
        assert sorted(resp.filtered_scopes) == sorted(["admin", "write"])
        assert resp.granted_scopes == ["read"]

    def test_response_default_scope_lists_empty(self):
        resp = APIKeyCreateResponse(
            key_id="k3",
            user_id="u3",
            name="Defaults",
            description=None,
            key_prefix="ak_default000",
            key_hash="hash",
            scopes=[],
            is_active=True,
            expires_at=None,
            never_expires=True,
            last_used_at=None,
            total_requests=0,
            created_at=datetime(2026, 1, 1),
            allowed_ips=[],
            api_key="ak_plaintext",
        )
        assert resp.requested_scopes == []
        assert resp.granted_scopes == []
        assert resp.filtered_scopes == []

    def test_create_key_response_includes_filtered_scopes_through_service(self, api_key_service):
        key_data = APIKeyCreate(
            name="BOPLA Response", scopes=["export", "read"], never_expires=True
        )
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-resp-1",
                key_data=key_data,
                created_by="user-resp-1",
                caller_scopes=["read"],
                is_admin=False,
            )
        )
        requested = list(key_data.scopes)
        granted = list(api_key.scopes)
        filtered = sorted(set(requested) - set(granted))
        response = APIKeyCreateResponse(
            **api_key.model_dump(),
            api_key=plaintext,
            requested_scopes=requested,
            granted_scopes=granted,
            filtered_scopes=filtered,
        )
        assert response.filtered_scopes == ["export"]
        assert response.granted_scopes == ["read"]
        assert response.requested_scopes == ["export", "read"]


class TestAPIKeyDescription:
    def test_create_with_description_round_trips(self, api_key_service):
        from authglow.models.api_key import APIKeyResponse

        key_data = APIKeyCreate(
            name="With Description",
            scopes=["read"],
            never_expires=True,
            description="Production server backup automation, rotated 2026-Q3",
        )
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-desc-1", key_data=key_data, created_by="user-desc-1"
            )
        )
        assert api_key.description == "Production server backup automation, rotated 2026-Q3"
        response = APIKeyResponse(**api_key.model_dump())
        assert response.description == "Production server backup automation, rotated 2026-Q3"

    def test_create_without_description_defaults_to_none(self, api_key_service):
        key_data = APIKeyCreate(name="No Description", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-desc-2", key_data=key_data, created_by="user-desc-2"
            )
        )
        assert api_key.description is None

    def test_update_description_round_trips(self, api_key_service):
        key_data = APIKeyCreate(name="Updatable Desc", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-desc-3", key_data=key_data, created_by="user-desc-3"
            )
        )
        assert api_key.description is None

        updated = _run(
            api_key_service.update_key(
                api_key.key_id,
                {"description": "Now I remember: staging worker"},
            )
        )
        assert updated is not None
        assert updated.description == "Now I remember: staging worker"

    def test_update_without_description_keeps_existing(self, api_key_service):
        key_data = APIKeyCreate(
            name="Keep Desc",
            scopes=["read"],
            never_expires=True,
            description="Original context",
        )
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-desc-4", key_data=key_data, created_by="user-desc-4"
            )
        )
        updated = _run(api_key_service.update_key(api_key.key_id, {"name": "Renamed"}))
        assert updated.description == "Original context"
        assert updated.name == "Renamed"

    def test_update_can_clear_description_with_null(self, api_key_service):
        key_data = APIKeyCreate(
            name="Clear Desc",
            scopes=["read"],
            never_expires=True,
            description="Will be cleared",
        )
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-desc-5", key_data=key_data, created_by="user-desc-5"
            )
        )
        updated = _run(api_key_service.update_key(api_key.key_id, {"description": None}))
        assert updated.description is None

    def test_update_expires_in_days_recomputes_expiry_from_now(self, api_key_service):
        key_data = APIKeyCreate(name="Expiring Soon", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-exp-1", key_data=key_data, created_by="user-exp-1"
            )
        )
        assert api_key.expires_at is None

        updated = _run(api_key_service.update_key(api_key.key_id, {"expires_in_days": 30}))
        assert updated is not None
        assert updated.never_expires is False
        assert updated.expires_at is not None
        remaining = (updated.expires_at - utcnow()).total_seconds()
        assert 29 * 86400 < remaining <= 30 * 86400

    def test_update_never_expires_clears_existing_expiry(self, api_key_service):
        key_data = APIKeyCreate(name="Will Expire", scopes=["read"], expires_in_days=7)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-exp-2", key_data=key_data, created_by="user-exp-2"
            )
        )
        assert api_key.expires_at is not None

        updated = _run(api_key_service.update_key(api_key.key_id, {"never_expires": True}))
        assert updated is not None
        assert updated.expires_at is None
        assert updated.never_expires is True

    def test_update_days_window_wins_over_simultaneous_clear(self, api_key_service):
        key_data = APIKeyCreate(name="Both Flags", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-exp-3", key_data=key_data, created_by="user-exp-3"
            )
        )

        updated = _run(
            api_key_service.update_key(
                api_key.key_id, {"never_expires": True, "expires_in_days": 14}
            )
        )
        assert updated is not None
        # Explicit day-window wins over the simultaneous clear.
        assert updated.never_expires is False
        assert updated.expires_at is not None
        remaining = (updated.expires_at - utcnow()).total_seconds()
        assert 13 * 86400 < remaining <= 14 * 86400

    def test_update_without_expiry_fields_leaves_expiry_untouched(self, api_key_service):
        key_data = APIKeyCreate(name="Untouched Exp", scopes=["read"], expires_in_days=10)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-exp-4", key_data=key_data, created_by="user-exp-4"
            )
        )

        updated = _run(api_key_service.update_key(api_key.key_id, {"name": "Renamed"}))
        assert updated is not None
        assert updated.name == "Renamed"
        assert updated.expires_at == api_key.expires_at

    def test_allowed_ips_cidr_network_accepts_member_rejects_outside(self, api_key_service):
        key_data = APIKeyCreate(
            name="Cidr Key",
            scopes=["read"],
            allowed_ips=["198.51.100.0/24"],
            never_expires=True,
        )
        api_key, plaintext = _run(
            api_key_service.create_key(
                user_id="user-cidr-1", key_data=key_data, created_by="user-cidr-1"
            )
        )

        member = _run(api_key_service.validate_and_track(plaintext, ip_address="198.51.100.77"))
        assert member is not None
        assert member.key_id == api_key.key_id

        outside = _run(api_key_service.validate_and_track(plaintext, ip_address="203.0.113.5"))
        assert outside is None

    def test_allowed_ips_exact_ip_entry_still_matches(self, api_key_service):
        key_data = APIKeyCreate(
            name="Exact Ip Key",
            scopes=["read"],
            allowed_ips=["203.0.113.5"],
            never_expires=True,
        )
        _, plaintext = _run(
            api_key_service.create_key(
                user_id="user-cidr-2", key_data=key_data, created_by="user-cidr-2"
            )
        )
        ok = _run(api_key_service.validate_and_track(plaintext, ip_address="203.0.113.5"))
        assert ok is not None
        other = _run(api_key_service.validate_and_track(plaintext, ip_address="203.0.113.6"))
        assert other is None

    def test_allowed_ips_unparseable_entry_fails_closed(self, api_key_service):
        """A typo in the allowlist must never open the door: unparseable
        entries match nothing."""
        key_data = APIKeyCreate(
            name="Typo Key",
            scopes=["read"],
            allowed_ips=["not-an-ip-or-cidr"],
            never_expires=True,
        )
        _, plaintext = _run(
            api_key_service.create_key(
                user_id="user-cidr-3", key_data=key_data, created_by="user-cidr-3"
            )
        )
        blocked = _run(api_key_service.validate_and_track(plaintext, ip_address="198.51.100.77"))
        assert blocked is None

    def test_create_rejects_comma_joined_scope_token(self):
        """RFC 6749 §3.3: scopes are space-delimited. 'read,write' is a
        CSV habit, never a valid token — rejected at the model layer."""
        from pydantic import ValidationError

        with pytest.raises(ValidationError, match="Invalid scope token"):
            APIKeyCreate(name="Csv Key", scopes=["read", "read,write"])

    def test_update_rejects_comma_joined_scope_token(self, api_key_service):
        from pydantic import ValidationError

        key_data = APIKeyCreate(name="Patch Csv", scopes=["read"], never_expires=True)
        api_key, _ = _run(
            api_key_service.create_key(
                user_id="user-cidr-4", key_data=key_data, created_by="user-cidr-4"
            )
        )
        with pytest.raises(ValidationError, match="Invalid scope token"):
            APIKeyUpdate(scopes=["write,admin"])
