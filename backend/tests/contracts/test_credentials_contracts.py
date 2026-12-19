"""Contract tests: credentials, sessions, MFA, blacklist repositories."""

from __future__ import annotations

from authglow.core.datetime import utcnow
from authglow.repositories.protocols import (
    BackupCodeAttemptRepository,
    BackupCodeRepository,
    CSRFTokenRepository,
    EmailVerificationRepository,
    PasswordResetRepository,
    PhoneVerificationRepository,
    SessionRepository,
    TokenBlacklistRepository,
    TrustedDeviceRepository,
)

from .factories import (
    make_backup_attempt,
    make_backup_codes,
    make_consent_session,
    make_email_verification,
    make_mfa_session,
    make_password_reset,
    make_phone_verification,
    make_trusted_device,
)


class TestEmailVerificationRepositoryContract:
    async def test_create_get_update_delete_cleanup(self, backend):
        repo = backend.repo("email_verification")
        assert isinstance(repo, EmailVerificationRepository)
        token = make_email_verification(lookup="ev-1")
        await repo.create(token)
        loaded = await repo.get_by_lookup("ev-1")
        assert loaded is not None
        assert loaded.email == "user@example.com"
        loaded.used = True
        await repo.update(loaded)
        assert (await repo.get_by_lookup("ev-1")).used is True
        await repo.create(make_email_verification(lookup="ev-exp", minutes=-1))
        assert await repo.cleanup_expired() >= 1
        assert await repo.get_by_lookup("ev-exp") is None
        await repo.delete("ev-1")
        assert await repo.get_by_lookup("ev-1") is None
        await repo.delete("missing")


class TestPhoneVerificationRepositoryContract:
    async def test_create_list_update_and_cleanup(self, backend):
        repo = backend.repo("phone_verification")
        assert isinstance(repo, PhoneVerificationRepository)
        await repo.create(make_phone_verification(lookup="pv-1"))
        await repo.create(make_phone_verification(user_id="user-2", lookup="pv-2"))
        loaded = await repo.get_by_lookup("pv-1")
        assert loaded is not None
        loaded.attempts = 1
        await repo.update(loaded)
        assert (await repo.get_by_lookup("pv-1")).attempts == 1
        assert len(await repo.list_for_phone("+39123456789")) >= 1
        await repo.create(make_phone_verification(lookup="pv-exp", minutes=-1))
        assert await repo.cleanup_expired() >= 1
        assert await repo.get_by_lookup("pv-exp") is None
        await repo.delete("pv-1")
        assert await repo.get_by_lookup("pv-1") is None


class TestPasswordResetRepositoryContract:
    async def test_create_lookup_list_update_delete_stats(self, backend):
        repo = backend.repo("password_reset")
        assert isinstance(repo, PasswordResetRepository)
        token = make_password_reset("user-1", "pr-1")
        await repo.create(token)
        loaded = await repo.get_by_token_lookup("pr-1")
        assert loaded is not None
        assert loaded.email == "user@example.com"

        loaded.is_used = True
        await repo.update(loaded)
        assert (await repo.get_by_token_lookup("pr-1")).is_used is True
        assert await repo.list_for_user("user-1", active_only=True) == []
        assert len(await repo.list_for_user("user-1", active_only=False)) == 1
        all_tokens = await repo.list_all(limit=10, offset=0)
        assert len(all_tokens) == 1
        stats = await repo.stats()
        assert stats["total"] == 1
        assert await repo.delete_by_token_lookup("pr-1") is True
        assert await repo.get_by_token_lookup("pr-1") is None
        assert await repo.delete_by_token_lookup("pr-1") is False

    async def test_cleanup_expired(self, backend):
        repo = backend.repo("password_reset")
        await repo.create(make_password_reset("user-1", "pr-exp", minutes=-25 * 60))
        assert await repo.cleanup_expired() == 1
        assert await repo.get_by_token_lookup("pr-exp") is None


class TestSessionRepositoryContract:
    async def test_mfa_session_roundtrip(self, backend):
        repo = backend.repo("session")
        assert isinstance(repo, SessionRepository)
        session = make_mfa_session("mfa-1")
        await repo.save_mfa_session(session)
        loaded = await repo.get_mfa_session("mfa-1")
        assert loaded is not None
        assert loaded.user_id == "user-1"
        await repo.delete_mfa_session("mfa-1")
        assert await repo.get_mfa_session("mfa-1") is None
        await repo.delete_mfa_session("missing")

    async def test_expired_mfa_session_is_returned_raw(self, backend):
        """Expiry is a service-layer concern: the repository returns
        the stored record as-is."""
        repo = backend.repo("session")
        await repo.save_mfa_session(make_mfa_session("mfa-exp", minutes=-1))
        loaded = await repo.get_mfa_session("mfa-exp")
        assert loaded is not None
        assert loaded.expires_at < utcnow()

    async def test_consent_session_roundtrip(self, backend):
        repo = backend.repo("session")
        data = make_consent_session("consent-1")
        await repo.save_consent_session(data)
        loaded = await repo.get_consent_session("consent-1")
        assert loaded is not None
        assert loaded["user_id"] == "user-1"
        await repo.delete_consent_session("consent-1")
        assert await repo.get_consent_session("consent-1") is None
        await repo.delete_consent_session("missing")


class TestCSRFTokenRepositoryContract:
    async def test_save_get_delete_cleanup(self, backend):
        repo = backend.repo("csrf_token")
        assert isinstance(repo, CSRFTokenRepository)
        await repo.save("sess-1", "token-hash", 9999999999.0, 1.0)
        loaded = await repo.get("sess-1")
        assert loaded is not None
        assert loaded["token_hash"] == "token-hash"
        await repo.delete("sess-1")
        assert await repo.get("sess-1") is None
        await repo.delete("missing")

        await repo.save("sess-exp", "token-hash", 1.0, 0.0)
        await repo.cleanup_expired()
        assert await repo.get("sess-exp") is None


class TestMFARepositoryContracts:
    async def test_backup_codes_use_code_atomic(self, backend):
        repo = backend.repo("backup_code")
        assert isinstance(repo, BackupCodeRepository)
        await repo.save(make_backup_codes("u-mfa", count=2))
        loaded = await repo.get("u-mfa")
        assert loaded is not None
        assert await repo.use_code("u-mfa", "hash-0") is True
        assert await repo.use_code("u-mfa", "hash-0") is False
        assert await repo.use_code("missing", "hash-0") is False
        after = await repo.get("u-mfa")
        assert after is not None
        assert after.used_count == 1

    async def test_backup_attempt_save_get_delete(self, backend):
        repo = backend.repo("backup_code_attempt")
        assert isinstance(repo, BackupCodeAttemptRepository)
        await repo.save(make_backup_attempt("u-att", failed=2))
        loaded = await repo.get("u-att")
        assert loaded is not None
        assert loaded.failed_attempts == 2
        await repo.delete("u-att")
        assert await repo.get("u-att") is None

    async def test_trusted_device_lifecycle(self, backend):
        repo = backend.repo("trusted_device")
        assert isinstance(repo, TrustedDeviceRepository)
        device = make_trusted_device("u-dev", "fp-a")
        await repo.add(device)
        loaded = await repo.get(device.id)
        assert loaded is not None
        assert loaded.device_fingerprint == "fp-a"
        assert (await repo.find_trusted("u-dev", "fp-a")) is not None
        found = await repo.list_for_user("u-dev")
        assert [d.device_fingerprint for d in found] == ["fp-a"]
        device.name = "Renamed"
        await repo.update(device)
        assert (await repo.get(device.id)).name == "Renamed"
        assert await repo.delete(device.id) is True
        assert await repo.get(device.id) is None
        assert await repo.delete(device.id) is False


class TestTokenBlacklistRepositoryContract:
    async def test_save_exists_delete_load_cleanup(self, backend):
        repo = backend.repo("token_blacklist")
        assert isinstance(repo, TokenBlacklistRepository)
        await repo.save("jti-1", 9999999999.0)
        assert await repo.exists("jti-1") is True
        assert await repo.exists("jti-missing") is False
        loaded = await repo.load_all()
        assert len(loaded) == 1

        assert await repo.delete("jti-1") is True
        assert await repo.delete("jti-1") is False
        assert await repo.exists("jti-1") is False

        await repo.save("jti-exp", 1.0)
        assert await repo.cleanup_expired() >= 1
        assert await repo.exists("jti-exp") is False
