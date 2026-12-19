"""PG-06 / D3: canonical email lookup key and shared user PII helpers."""

from __future__ import annotations

import hashlib
import hmac

from authglow.core.crypto import email_lookup_key, hash_index_key
from authglow.core.pii import PII_FIELDS, decrypt_user_pii, encrypt_user_pii


class TestEmailLookupKey:
    def test_known_vector_and_normalisation(self):
        expected = hmac.new(b"secret-key", b"user@example.com", hashlib.sha256).hexdigest()
        assert email_lookup_key("secret-key", "user@example.com") == expected
        assert email_lookup_key("secret-key", "User@Example.COM") == expected

    def test_depends_on_secret_key(self):
        assert email_lookup_key("secret-a", "user@example.com") != email_lookup_key(
            "secret-b", "user@example.com"
        )

    def test_matches_file_index_key_for_lowercase_email(self, test_settings):
        assert email_lookup_key(
            test_settings.secret_key, "User@Example.com"
        ) == hash_index_key("user@example.com")


class TestSharedUserPIIHelpers:
    def test_encrypt_and_decrypt_roundtrip_without_mutating_input(self):
        original = {
            "id": "u-1",
            "email": "alice@example.com",
            "first_name": "Alice",
            "last_name": "Smith",
            "phone": "+39123456789",
            "avatar_url": "https://example.com/avatar.png",
            "scopes": ["read"],
            "is_active": True,
        }
        snapshot = dict(original)

        encrypted = encrypt_user_pii(original)
        assert original == snapshot
        for field in PII_FIELDS:
            assert encrypted[field] != original[field]
            assert original[field] not in str(encrypted[field])
        assert encrypted["id"] == "u-1"
        assert encrypted["scopes"] == ["read"]
        assert encrypted["is_active"] is True

        decrypted = decrypt_user_pii(encrypted)
        assert decrypted == original

    def test_missing_and_empty_pii_fields_are_preserved(self):
        data = {"id": "u-2", "email": "", "first_name": None}
        encrypted = encrypt_user_pii(data)
        assert encrypted == data
        assert decrypt_user_pii(encrypted) == data
