import pytest
from unittest.mock import patch, AsyncMock
from fastapi import Request


def _make_admin_user():
    from authglow.models.user import User

    return User(
        id="admin-test-1",
        email="admin@authglow.io",
        hashed_password="not-used-in-test",
        is_active=True,
        scopes=["read", "write"],
    )


def _make_existing_user():
    from authglow.models.user import User

    return User(
        id="user-to-update",
        email="existing@example.com",
        hashed_password="hashed-password-here",
        is_active=True,
        email_verified=False,
        first_name="OldFirst",
        last_name="OldLast",
        scopes=["read", "write"],
    )


def _make_request():
    """Create a minimal Request with the state that slowapi's limiter expects."""
    request = Request({"type": "http", "method": "PUT", "path": "", "headers": []})
    request.state.view_rate_limit = None
    return request


class TestUpdateUserFields:
    def test_update_first_name(self):
        import asyncio
        from authglow.api.admin import update_user
        from authglow.models.admin import UserUpdate

        existing = _make_existing_user()
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_storage.update_user = AsyncMock(return_value=existing)
        mock_audit = AsyncMock()

        update_data = UserUpdate(first_name="NewFirst")

        result = asyncio.get_event_loop().run_until_complete(
            update_user(
                user_id="user-to-update",
                update_data=update_data,
                current_user=_make_admin_user(),
                storage=mock_storage,
                audit_service=mock_audit,
            )
        )

        assert result.first_name == "NewFirst"
        assert result.last_name == "OldLast"
        assert result.email == "existing@example.com"

    def test_update_last_name(self):
        import asyncio
        from authglow.api.admin import update_user
        from authglow.models.admin import UserUpdate

        existing = _make_existing_user()
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_storage.update_user = AsyncMock(return_value=existing)
        mock_audit = AsyncMock()

        update_data = UserUpdate(last_name="NewLast")

        result = asyncio.get_event_loop().run_until_complete(
            update_user(
                user_id="user-to-update",
                update_data=update_data,
                current_user=_make_admin_user(),
                storage=mock_storage,
                audit_service=mock_audit,
            )
        )

        assert result.last_name == "NewLast"
        assert result.first_name == "OldFirst"

    def test_update_email_verified(self):
        import asyncio
        from authglow.api.admin import update_user
        from authglow.models.admin import UserUpdate

        existing = _make_existing_user()
        existing.email_verified = False
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_storage.update_user = AsyncMock(return_value=existing)
        mock_audit = AsyncMock()

        update_data = UserUpdate(email_verified=True)

        result = asyncio.get_event_loop().run_until_complete(
            update_user(
                user_id="user-to-update",
                update_data=update_data,
                current_user=_make_admin_user(),
                storage=mock_storage,
                audit_service=mock_audit,
            )
        )

        assert result.email_verified is True

    def test_update_partial_does_not_clear_other_fields(self):
        import asyncio
        from authglow.api.admin import update_user
        from authglow.models.admin import UserUpdate

        existing = _make_existing_user()
        existing.scopes = ["read", "write", "export"]
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_storage.update_user = AsyncMock(return_value=existing)
        mock_audit = AsyncMock()

        update_data = UserUpdate(first_name="OnlyFirst")

        result = asyncio.get_event_loop().run_until_complete(
            update_user(
                user_id="user-to-update",
                update_data=update_data,
                current_user=_make_admin_user(),
                storage=mock_storage,
                audit_service=mock_audit,
            )
        )

        assert result.first_name == "OnlyFirst"
        assert result.last_name == "OldLast"
        assert result.is_active is True
        assert result.scopes == ["read", "write", "export"]

    def test_update_all_fields_at_once(self):
        import asyncio
        from authglow.api.admin import update_user
        from authglow.models.admin import UserUpdate

        existing = _make_existing_user()
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_storage.update_user = AsyncMock(return_value=existing)
        mock_audit = AsyncMock()

        update_data = UserUpdate(
            first_name="NewFirst",
            last_name="NewLast",
            email_verified=True,
            scopes=["export"],
            is_active=False,
        )

        result = asyncio.get_event_loop().run_until_complete(
            update_user(
                user_id="user-to-update",
                update_data=update_data,
                current_user=_make_admin_user(),
                storage=mock_storage,
                audit_service=mock_audit,
            )
        )

        assert result.first_name == "NewFirst"
        assert result.last_name == "NewLast"
        assert result.email_verified is True
        assert result.is_active is False
        assert result.scopes == ["export"]

    def test_update_nonexistent_user_returns_404(self):
        import asyncio
        from fastapi import HTTPException
        from authglow.api.admin import update_user
        from authglow.models.admin import UserUpdate

        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=None)
        mock_audit = AsyncMock()

        update_data = UserUpdate(first_name="NewFirst")

        with pytest.raises(HTTPException) as exc_info:
            asyncio.get_event_loop().run_until_complete(
                update_user(
                    user_id="nonexistent-id",
                    update_data=update_data,
                    current_user=_make_admin_user(),
                    storage=mock_storage,
                    audit_service=mock_audit,
                )
            )

        assert exc_info.value.status_code == 404

    def test_bootstrap_admin_cannot_be_deactivated(self):
        import asyncio
        from fastapi import HTTPException
        from authglow.api.admin import update_user
        from authglow.models.admin import UserUpdate

        existing = _make_existing_user()
        existing.is_bootstrap = True
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_audit = AsyncMock()

        update_data = UserUpdate(is_active=False)

        with pytest.raises(HTTPException) as exc_info:
            asyncio.get_event_loop().run_until_complete(
                update_user(
                    user_id="user-to-update",
                    update_data=update_data,
                    current_user=_make_admin_user(),
                    storage=mock_storage,
                    audit_service=mock_audit,
                )
            )

        assert exc_info.value.status_code == 400
        mock_storage.update_user.assert_not_called()

    def test_bootstrap_admin_can_still_be_updated_and_activated(self):
        import asyncio
        from authglow.api.admin import update_user
        from authglow.models.admin import UserUpdate

        existing = _make_existing_user()
        existing.is_bootstrap = True
        existing.is_active = True
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_storage.update_user = AsyncMock(return_value=existing)
        mock_audit = AsyncMock()

        update_data = UserUpdate(first_name="NewFirst", is_active=True)

        result = asyncio.get_event_loop().run_until_complete(
            update_user(
                user_id="user-to-update",
                update_data=update_data,
                current_user=_make_admin_user(),
                storage=mock_storage,
                audit_service=mock_audit,
            )
        )

        assert result.first_name == "NewFirst"
        assert result.is_active is True


class TestUpdateUserScopes:
    def test_update_scopes_replaces_list(self):
        import asyncio
        from authglow.api.admin import update_user
        from authglow.models.admin import UserUpdate

        existing = _make_existing_user()
        existing.scopes = ["read", "write"]
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_storage.update_user = AsyncMock(return_value=existing)
        mock_audit = AsyncMock()

        update_data = UserUpdate(scopes=["export", "read"])

        result = asyncio.get_event_loop().run_until_complete(
            update_user(
                user_id="user-to-update",
                update_data=update_data,
                current_user=_make_admin_user(),
                storage=mock_storage,
                audit_service=mock_audit,
            )
        )

        assert result.scopes == ["export", "read"]

    def test_empty_scopes_clears_list(self):
        import asyncio
        from authglow.api.admin import update_user
        from authglow.models.admin import UserUpdate

        existing = _make_existing_user()
        existing.scopes = ["read", "write"]
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_storage.update_user = AsyncMock(return_value=existing)
        mock_audit = AsyncMock()

        update_data = UserUpdate(scopes=[])

        result = asyncio.get_event_loop().run_until_complete(
            update_user(
                user_id="user-to-update",
                update_data=update_data,
                current_user=_make_admin_user(),
                storage=mock_storage,
                audit_service=mock_audit,
            )
        )

        assert result.scopes == []

    def test_scopes_unchanged_when_not_provided(self):
        import asyncio
        from authglow.api.admin import update_user
        from authglow.models.admin import UserUpdate

        existing = _make_existing_user()
        existing.scopes = ["read", "write"]
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_storage.update_user = AsyncMock(return_value=existing)
        mock_audit = AsyncMock()

        update_data = UserUpdate(first_name="OnlyFirst")

        result = asyncio.get_event_loop().run_until_complete(
            update_user(
                user_id="user-to-update",
                update_data=update_data,
                current_user=_make_admin_user(),
                storage=mock_storage,
                audit_service=mock_audit,
            )
        )

        assert result.scopes == ["read", "write"]


class TestBulkUserOperationBootstrap:
    def test_bulk_deactivate_skips_bootstrap_admin(self):
        import asyncio
        from authglow.api.admin import bulk_user_operation
        from authglow.models.admin import BulkUserOperation

        admin = _make_admin_user()
        bootstrap = _make_existing_user()
        bootstrap.id = "bootstrap-id"
        bootstrap.is_bootstrap = True
        bootstrap.is_active = True

        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=bootstrap)
        mock_audit = AsyncMock()

        operation = BulkUserOperation(user_ids=["bootstrap-id"], operation="deactivate")

        result = asyncio.get_event_loop().run_until_complete(
            bulk_user_operation(
                request=_make_request(),
                operation=operation,
                current_user=admin,
                storage=mock_storage,
                audit_service=mock_audit,
            )
        )

        assert result["success"] == 0
        assert result["failed"] == 1
        assert "bootstrap" in result["errors"][0].lower()
        assert bootstrap.is_active is True
        mock_storage.update_user.assert_not_called()

    def test_bulk_deactivate_skips_own_account(self):
        import asyncio
        from authglow.api.admin import bulk_user_operation
        from authglow.models.admin import BulkUserOperation

        admin = _make_admin_user()
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=admin)
        mock_audit = AsyncMock()

        operation = BulkUserOperation(user_ids=[admin.id], operation="deactivate")

        result = asyncio.get_event_loop().run_until_complete(
            bulk_user_operation(
                request=_make_request(),
                operation=operation,
                current_user=admin,
                storage=mock_storage,
                audit_service=mock_audit,
            )
        )

        assert result["failed"] == 1


class TestAdminSecurityEvents:
    """Every admin user mutation must land in the profile Security Events tab."""

    def _patch_recorders(self):
        from authglow.services.admin_action import AdminActionService
        from authglow.services.security_event import SecurityEventService

        return (
            patch.object(AdminActionService, "record_action", new=AsyncMock()),
            patch.object(SecurityEventService, "record_event", new=AsyncMock()),
        )

    def test_suspend_records_security_event(self):
        import asyncio
        from authglow.api.admin import suspend_user
        from authglow.models.admin import SuspendRequest

        existing = _make_existing_user()
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_storage.update_user = AsyncMock(return_value=existing)
        mock_audit = AsyncMock()

        action_patch, event_patch = self._patch_recorders()
        with action_patch as mock_action, event_patch as mock_event:
            result = asyncio.get_event_loop().run_until_complete(
                suspend_user(
                    user_id="user-to-update",
                    body=SuspendRequest(duration_hours=24),
                    current_user=_make_admin_user(),
                    storage=mock_storage,
                    audit_service=mock_audit,
                )
            )

        assert "suspended_until" in result
        mock_action.assert_awaited_once()
        assert mock_action.call_args.kwargs["action_type"] == "user_suspended"
        mock_event.assert_awaited_once()
        assert mock_event.call_args.kwargs["event_type"] == "account_suspended_by_admin"
        assert mock_event.call_args.kwargs["user_id"] == "user-to-update"

    def test_unsuspend_records_security_event(self):
        import asyncio
        from datetime import timedelta

        from authglow.api.admin import unsuspend_user
        from authglow.core.datetime import utcnow

        existing = _make_existing_user()
        existing.suspended_until = utcnow() + timedelta(hours=1)
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_storage.update_user = AsyncMock(return_value=existing)
        mock_audit = AsyncMock()

        action_patch, event_patch = self._patch_recorders()
        with action_patch as mock_action, event_patch as mock_event:
            asyncio.get_event_loop().run_until_complete(
                unsuspend_user(
                    user_id="user-to-update",
                    current_user=_make_admin_user(),
                    storage=mock_storage,
                    audit_service=mock_audit,
                )
            )

        assert mock_action.call_args.kwargs["action_type"] == "user_unsuspended"
        mock_event.assert_awaited_once()
        assert mock_event.call_args.kwargs["event_type"] == "account_unsuspended_by_admin"

    def test_update_non_email_records_security_event(self):
        import asyncio
        from authglow.api.admin import update_user
        from authglow.models.admin import UserUpdate

        existing = _make_existing_user()
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_storage.update_user = AsyncMock(return_value=existing)
        mock_audit = AsyncMock()

        action_patch, event_patch = self._patch_recorders()
        with action_patch, event_patch as mock_event:
            asyncio.get_event_loop().run_until_complete(
                update_user(
                    user_id="user-to-update",
                    update_data=UserUpdate(first_name="NewFirst"),
                    current_user=_make_admin_user(),
                    storage=mock_storage,
                    audit_service=mock_audit,
                )
            )

        mock_event.assert_awaited_once()
        assert mock_event.call_args.kwargs["event_type"] == "user_updated_by_admin"

    def test_reset_failed_attempts_records_security_event(self):
        import asyncio
        from authglow.api.admin import reset_failed_attempts

        existing = _make_existing_user()
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_storage.clear_failed_login_attempts = AsyncMock()
        mock_audit = AsyncMock()

        action_patch, event_patch = self._patch_recorders()
        with action_patch, event_patch as mock_event:
            asyncio.get_event_loop().run_until_complete(
                reset_failed_attempts(
                    request=_make_request(),
                    user_id="user-to-update",
                    current_user=_make_admin_user(),
                    storage=mock_storage,
                    audit_service=mock_audit,
                )
            )

        mock_event.assert_awaited_once()
        assert mock_event.call_args.kwargs["event_type"] == "failed_attempts_reset_by_admin"

    def test_bulk_deactivate_records_per_user_events(self):
        import asyncio
        from authglow.api.admin import bulk_user_operation
        from authglow.models.admin import BulkUserOperation

        admin = _make_admin_user()
        target = _make_existing_user()
        target.id = "target-1"
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=target)
        mock_storage.update_user = AsyncMock(return_value=target)
        mock_audit = AsyncMock()

        operation = BulkUserOperation(user_ids=["target-1"], operation="deactivate")

        action_patch, event_patch = self._patch_recorders()
        with action_patch as mock_action, event_patch as mock_event:
            result = asyncio.get_event_loop().run_until_complete(
                bulk_user_operation(
                    request=_make_request(),
                    operation=operation,
                    current_user=admin,
                    storage=mock_storage,
                    audit_service=mock_audit,
                )
            )

        assert result["success"] == 1
        mock_action.assert_awaited_once()
        assert mock_action.call_args.kwargs["action_type"] == "user_deactivated"
        mock_event.assert_awaited_once()
        assert mock_event.call_args.kwargs["event_type"] == "user_deactivated_by_admin"
        assert mock_event.call_args.kwargs["user_id"] == "target-1"


class TestRevokeSingleSessionSecurityEvent:
    def test_revoke_single_session_records_security_event(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        from authglow.api import admin_sessions as admin_sessions_mod

        rt = SimpleNamespace(user_id="user-0", client_id="cid-1")
        mock_rt_svc = MagicMock()
        mock_rt_svc.get_refresh_token_by_id = AsyncMock(return_value=rt)
        mock_rt_svc.revoke_token_by_id = AsyncMock(return_value=True)
        target = _make_existing_user()
        mock_user_storage = MagicMock()
        mock_user_storage.get_user = AsyncMock(return_value=target)
        mock_audit = AsyncMock()

        action_patch, event_patch = TestAdminSecurityEvents()._patch_recorders()
        with (
            patch.object(admin_sessions_mod, "RefreshTokenService", return_value=mock_rt_svc),
            patch.object(admin_sessions_mod, "UserStorage", return_value=mock_user_storage),
            action_patch as mock_action,
            event_patch as mock_event,
        ):
            result = asyncio.get_event_loop().run_until_complete(
                admin_sessions_mod.revoke_refresh_token_admin(
                    token_id="tok-1",
                    current_user=_make_admin_user(),
                    audit_service=mock_audit,
                )
            )

        assert result["message"] == "Token revoked successfully"
        mock_action.assert_awaited_once()
        assert mock_action.call_args.kwargs["action_type"] == "session_revoked"
        assert mock_action.call_args.kwargs["target_user_id"] == "user-0"
        mock_event.assert_awaited_once()
        assert mock_event.call_args.kwargs["event_type"] == "session_revoked_by_admin"
        assert mock_event.call_args.kwargs["user_id"] == "user-0"

    def test_revoke_missing_token_records_nothing(self):
        import asyncio
        from unittest.mock import MagicMock

        import pytest
        from fastapi import HTTPException

        from authglow.api import admin_sessions as admin_sessions_mod

        mock_rt_svc = MagicMock()
        mock_rt_svc.get_refresh_token_by_id = AsyncMock(return_value=None)
        mock_audit = AsyncMock()

        action_patch, event_patch = TestAdminSecurityEvents()._patch_recorders()
        with (
            patch.object(admin_sessions_mod, "RefreshTokenService", return_value=mock_rt_svc),
            action_patch as mock_action,
            event_patch as mock_event,
        ):
            with pytest.raises(HTTPException) as exc:
                asyncio.get_event_loop().run_until_complete(
                    admin_sessions_mod.revoke_refresh_token_admin(
                        token_id="nope",
                        current_user=_make_admin_user(),
                        audit_service=mock_audit,
                    )
                )

        assert exc.value.status_code == 404
        mock_action.assert_not_awaited()
        mock_event.assert_not_awaited()


class TestUpdateUserAuditLogging:
    def test_update_logs_audit_event(self):
        import asyncio
        from authglow.api.admin import update_user
        from authglow.models.admin import UserUpdate

        existing = _make_existing_user()
        mock_storage = AsyncMock()
        mock_storage.get_user = AsyncMock(return_value=existing)
        mock_storage.update_user = AsyncMock(return_value=existing)
        mock_audit = AsyncMock()

        update_data = UserUpdate(first_name="NewFirst")

        asyncio.get_event_loop().run_until_complete(
            update_user(
                user_id="user-to-update",
                update_data=update_data,
                current_user=_make_admin_user(),
                storage=mock_storage,
                audit_service=mock_audit,
            )
        )

        mock_audit.log_event.assert_called_once()
        call_kwargs = mock_audit.log_event.call_args[1]
        assert call_kwargs["event_type"] == "admin_user_updated"
        metadata = call_kwargs["metadata"]
        assert metadata.target_user_id == "user-to-update"
        assert metadata.fields_changed == ["first_name"]
