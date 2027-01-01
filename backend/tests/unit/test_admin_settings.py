import inspect
from unittest.mock import patch


class TestAdminSettingsEndpointStructure:
    def test_router_has_settings_endpoints(self):
        from authglow.api.admin_settings import router

        paths = set()
        for r in router.routes:
            if hasattr(r, "path"):
                paths.add(r.path)
        assert "/api/admin/settings" in paths
        assert "/api/admin/settings/schema" in paths

    def test_settings_endpoint_supports_admin_patch(self):
        """The settings API exposes PATCH for admin edits (persisted to
        the SettingsOverrideRepository and live-applied). Only GET and
        PATCH may exist — no PUT/DELETE surface."""
        from authglow.api.admin_settings import router

        methods_by_path: dict = {}
        for r in router.routes:
            if hasattr(r, "methods") and hasattr(r, "path"):
                if r.path.startswith("/api/admin/settings"):
                    methods_by_path.setdefault(r.path, set()).update(r.methods)

        assert methods_by_path.get("/api/admin/settings") == {"GET", "PATCH"}
        assert methods_by_path.get("/api/admin/settings/schema") == {"GET"}

    def test_get_settings_returns_grouped_data(self):
        from authglow.api.admin_settings import _get_settings_fields, _FIELD_META, _CATEGORY_ORDER

        with patch("authglow.core.config.get_settings") as mock_get:
            from authglow.core.config import Settings

            mock_get.return_value = Settings(secret_key="0" * 32)
            fields = _get_settings_fields(mock_get.return_value)

        assert len(fields) > 0
        keys = {f["key"] for f in fields}
        assert "secret_key" not in keys  # excluded
        assert "database_url" not in keys  # connection secret, excluded
        assert "app_name" in keys
        assert all(f["category"] in _CATEGORY_ORDER for f in fields)

    def test_field_meta_covers_all_categorized_fields(self):
        import pathlib
        from authglow.api.admin_settings import _FIELD_META, _EXCLUDED_FIELDS

        config_path = pathlib.Path(__file__).parent.parent.parent / "authglow" / "core" / "config.py"
        source = config_path.read_text()
        import re

        field_names = set(re.findall(r"^\s+(\w+):\s", source, re.MULTILINE))
        excluded_in_meta = _EXCLUDED_FIELDS | {
            "auth_cookie_secure", "is_production", "model_config",
            "get_storage_options", "get_cors_origins", "get_cors_methods",
            "get_cors_headers", "get_trusted_proxies", "def",
        }
        categorized = set(_FIELD_META.keys())
        missing = field_names - excluded_in_meta - categorized
        acceptable_missing = {
            "host", "port", "keys_dir", "private_key_path", "public_key_path",
            "model_config",
            # Local variables from helper functions in config.py (not Settings fields)
            "keyring_path", "keyring", "kid", "old_kid", "key_size",
            "rotation_days", "auto_rotate", "options", "smtp_username", "try",
            "finally", "Implementation",
            # Doc-comment text matched by the naive regex (e.g.
            # ``# Security: the file is written in plaintext...``).
            "Security",
            # Internal refresher tick for admin runtime config — never
            # exposed in the admin UI (self-referential footgun).
            "admin_config_refresh_seconds",
            # Blacklist disk-sweep interval: bound once at lifespan start,
            # a runtime override would only apply on restart — same
            # rationale as admin_config_refresh_seconds.
            "token_blacklist_cleanup_seconds",
            # Bound at app creation from the env var, so a runtime override
            # would be a no-op — intentionally not admin-editable.
            "enable_docs",
        }
        unexpected = missing - acceptable_missing
        assert not unexpected, f"Fields in config.py but not in _FIELD_META: {unexpected}"

    def test_frontend_base_url_not_duplicated(self):
        import pathlib
        config_path = pathlib.Path(__file__).parent.parent.parent / "authglow" / "core" / "config.py"
        source = config_path.read_text()
        count = source.count("frontend_base_url")
        assert count == 1, f"frontend_base_url appears {count} times in config.py source"

    def test_dcr_settings_exposed_in_admin_metadata(self, test_settings):
        from authglow.api.admin_settings import _get_settings_fields

        fields = {f["key"]: f for f in _get_settings_fields(test_settings)}
        assert "dcr_enabled" in fields
        assert fields["dcr_enabled"]["category"] == "oauth2"
        assert fields["dcr_enabled"]["editable"] is True
        assert fields["dcr_enabled"]["type"] == "boolean"
        assert "dcr_max_request_bytes" in fields
        assert fields["dcr_max_request_bytes"]["type"] == "number"
