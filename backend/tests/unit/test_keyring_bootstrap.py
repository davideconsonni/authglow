"""PG-01: explicit keyring bootstrap and protocol-only JWTService access."""

import json
import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from authglow.core.keyring_bootstrap import bootstrap_keyring


def _stub_settings(keys_dir: str, *, repository_backend: str = "file") -> SimpleNamespace:
    return SimpleNamespace(
        keys_dir=keys_dir,
        secret_key="s" * 32,
        storage_backend="file",
        repository_backend=repository_backend,
        jwt_auto_rotate=False,
        jwt_key_rotation_days=90,
        get_storage_options=lambda: {},
    )


class TestSettingsDoesNotBootstrapKeyring:
    def test_settings_init_does_not_create_keyring(self, tmp_path):
        from authglow.core.config import Settings

        keys_dir = str(tmp_path / "keys")
        os.makedirs(keys_dir, exist_ok=True)
        Settings(
            secret_key="a" * 32,
            storage_path=str(tmp_path / "users"),
            storage_backend="file",
            keys_dir=keys_dir,
            jwt_auto_rotate=False,
            setup_token="preset-setup-token",
        )
        assert not os.path.exists(os.path.join(keys_dir, "keyring.json"))


class TestBootstrapKeyring:
    async def test_bootstrap_creates_keyring(self, tmp_path):
        keys_dir = str(tmp_path / "keys")
        os.makedirs(keys_dir, exist_ok=True)
        settings = _stub_settings(keys_dir)

        await bootstrap_keyring(settings)

        with open(os.path.join(keys_dir, "keyring.json"), encoding="utf-8") as f:
            keyring = json.load(f)
        assert keyring["active_kid"] in keyring["keys"]

    async def test_bootstrap_independent_of_repository_backend(self, tmp_path):
        keys_dir = str(tmp_path / "keys")
        os.makedirs(keys_dir, exist_ok=True)
        settings = _stub_settings(keys_dir, repository_backend="postgres")

        await bootstrap_keyring(settings)

        assert os.path.exists(os.path.join(keys_dir, "keyring.json"))

    async def test_bootstrap_is_idempotent(self, tmp_path):
        keys_dir = str(tmp_path / "keys")
        os.makedirs(keys_dir, exist_ok=True)
        settings = _stub_settings(keys_dir)

        await bootstrap_keyring(settings)
        with open(os.path.join(keys_dir, "keyring.json"), encoding="utf-8") as f:
            first = json.load(f)
        await bootstrap_keyring(settings)
        with open(os.path.join(keys_dir, "keyring.json"), encoding="utf-8") as f:
            second = json.load(f)
        assert first["active_kid"] == second["active_kid"]
        assert list(first["keys"]) == list(second["keys"])

    def test_get_keystore_repository_ignores_repository_backend(self, tmp_path):
        from authglow.repositories.dependencies import get_keystore_repository
        from authglow.repositories.file.keystore import FileKeyStoreRepository

        keys_dir = str(tmp_path / "keys")
        os.makedirs(keys_dir, exist_ok=True)
        repo = get_keystore_repository(
            settings=_stub_settings(keys_dir, repository_backend="postgres")
        )
        assert isinstance(repo, FileKeyStoreRepository)


class _ProtocolOnlyKeyStore:
    """Delegates only the public KeyStoreRepository methods.

    Deliberately exposes no ``_afs`` / ``_load_keyring`` / internal
    attributes so JWTService passes only if it sticks to the protocol.
    """

    def __init__(self, inner):
        self.__inner = inner

    async def get_active_keypair(self):
        return await self.__inner.get_active_keypair()

    async def get_keypair_by_kid(self, kid):
        return await self.__inner.get_keypair_by_kid(kid)

    async def get_public_keys(self):
        return await self.__inner.get_public_keys()

    async def read_public_key(self, kid):
        return await self.__inner.read_public_key(kid)

    async def read_keyring_fresh(self):
        return await self.__inner.read_keyring_fresh()

    async def rotate(self, secret_key, key_size=2048):
        return await self.__inner.rotate(secret_key, key_size=key_size)

    async def revoke(self, kid):
        return await self.__inner.revoke(kid)

    async def get_keyring_dict(self):
        return await self.__inner.get_keyring_dict()

    async def get_active_kid(self):
        return await self.__inner.get_active_kid()

    async def bootstrap_if_missing(self, secret_key, key_size=2048):
        return await self.__inner.bootstrap_if_missing(secret_key, key_size=key_size)

    async def auto_rotate_if_needed(self, secret_key, rotation_days, key_size=2048):
        return await self.__inner.auto_rotate_if_needed(
            secret_key, rotation_days, key_size=key_size
        )


class TestJWTServiceProtocolOnly:
    async def test_jwt_service_works_with_protocol_only_keystore(self, test_settings):
        from authglow.repositories.file.keystore import FileKeyStoreRepository
        from authglow.services.jwt import JWTService

        inner = FileKeyStoreRepository(settings=test_settings)
        proxy = _ProtocolOnlyKeyStore(inner)

        with (
            patch("authglow.services.jwt.get_settings", return_value=test_settings),
            patch(
                "authglow.repositories.dependencies.get_keystore_repository",
                return_value=proxy,
            ),
        ):
            svc = await JWTService.new()
            token = svc.create_access_token("user-1", "user-1@example.com", ["read"])
            decoded = await svc.decode_token(token)
            assert decoded is not None
            assert decoded.sub == "user-1"

            old_kid = svc._active_kid
            rotated = await svc.rotate_keys()
            assert rotated["old_kid"] == old_kid
            assert await svc.revoke_key(old_kid) is True
