"""Unit tests for the File-backed email-index repository.

Covers ``FileEmailIndexRepository`` (PERF-007 sharded layout).
The service-level behaviour (``UserStorage.create_user`` /
``update_email`` / ``delete_user``, which coordinate email index + user
file under ``named_lock``) is exercised by the existing test suite
(``test_storage.py``, ``test_admin_users_phase2.py``,
``test_admin_pagination.py``, ``test_concurrency.py``, etc.).

Each test class:

* instantiates the concrete repository against ``test_settings``;
* exercises the happy path and edge cases per method;
* validates Protocol conformance via ``isinstance(repo, <Protocol>)``.

Conventions:

* The repository lower-cases / HMAC-hashes the email internally.
  Test fixtures pass lower-cased emails to match the service
  layer's invariant.
* ``hash_index_key`` is exercised indirectly: after ``insert``,
  the shard file is JSON with the **HMAC-hashed** key, not the
  plaintext email.
"""

import json
from pathlib import Path
from typing import List

from authglow.core.crypto import hash_index_key
from authglow.repositories.file.email_index import (
    FileEmailIndexRepository,
)
from authglow.repositories.protocols import EmailIndexRepository


def _emails_sharing_shard(count: int) -> List[str]:
    """Return *count* emails whose HMAC keys share one shard prefix."""
    groups: dict[str, List[str]] = {}
    i = 0
    while True:
        email = f"user{i}@example.com"
        prefix = hash_index_key(email)[:2]
        bucket = groups.setdefault(prefix, [])
        bucket.append(email)
        if len(bucket) == count:
            return bucket
        i += 1


def _emails_in_different_shards() -> tuple[str, str]:
    """Return two emails whose HMAC keys land in different shards."""
    first = "user0@example.com"
    first_prefix = hash_index_key(first)[:2]
    i = 1
    while True:
        candidate = f"user{i}@example.com"
        if hash_index_key(candidate)[:2] != first_prefix:
            return first, candidate
        i += 1


# ---------------------------------------------------------------------------
# FileEmailIndexRepository
# ---------------------------------------------------------------------------


class TestFileEmailIndexRepository:
    def _make_repo(self, test_settings) -> FileEmailIndexRepository:
        return FileEmailIndexRepository(settings=test_settings)

    def test_satisfies_protocol(self, test_settings):
        repo = self._make_repo(test_settings)
        assert isinstance(repo, EmailIndexRepository)

    def test_has_all_protocol_methods(self, test_settings):
        repo = self._make_repo(test_settings)
        for method in ("lookup", "insert", "remove", "all"):
            assert hasattr(repo, method)
            assert callable(getattr(repo, method))

    def test_shard_dir_lives_at_storage_root(self, test_settings):
        repo = self._make_repo(test_settings)
        assert repo._shard_dir() == f"{repo._storage_root}/email_index"
        assert repo._legacy_index_path() == f"{repo._storage_root}/email_index.json"
        # _storage_path was collapsed back to the root (no "./"
        # subdir prefix leaking into the path).
        assert repo._storage_path == repo._storage_root

    # ----- insert + lookup -----

    async def test_insert_then_lookup(self, test_settings):
        repo = self._make_repo(test_settings)
        await repo.insert("alice@example.com", "user-1")
        assert await repo.lookup("alice@example.com") == "user-1"

    async def test_lookup_returns_none_for_unknown(self, test_settings):
        repo = self._make_repo(test_settings)
        assert await repo.lookup("nobody@example.com") is None

    async def test_insert_overwrites_existing(self, test_settings):
        repo = self._make_repo(test_settings)
        await repo.insert("bob@example.com", "user-old")
        await repo.insert("bob@example.com", "user-new")
        assert await repo.lookup("bob@example.com") == "user-new"

    async def test_index_uses_hmac_hashed_keys(self, test_settings):
        """The on-disk shard file MUST use HMAC-hashed keys (never the
        plaintext email). This is a security requirement."""
        repo = self._make_repo(test_settings)
        email = "plaintext@example.com"
        await repo.insert(email, "user-1")
        shard_path = repo._shard_path(repo._shard_for_email(email))
        with open(shard_path, encoding="utf-8") as f:
            data = json.load(f)
        assert email not in data
        assert hash_index_key(email) in data

    async def test_lookup_is_case_sensitive_via_hash(self, test_settings):
        """The repository hashes whatever the caller passes. The
        service layer is responsible for lower-casing emails before
        calling the repo. This test documents the contract:
        passing two different cases of the same email yields two
        different mappings (each with its own HMAC-hashed key)."""
        repo = self._make_repo(test_settings)
        await repo.insert("carol@example.com", "user-lc")
        await repo.insert("Carol@Example.com", "user-mixed")
        assert await repo.lookup("carol@example.com") == "user-lc"
        assert await repo.lookup("Carol@Example.com") == "user-mixed"

    async def test_write_touches_only_target_shard(self, test_settings, monkeypatch):
        repo = self._make_repo(test_settings)
        first, second = _emails_in_different_shards()
        await repo.insert(first, "user-1")

        writes: List[str] = []
        original = repo._write_shard

        async def recording_write(shard, index):
            writes.append(shard)
            await original(shard, index)

        monkeypatch.setattr(repo, "_write_shard", recording_write)
        await repo.insert(second, "user-2")

        assert writes == [repo._shard_for_email(second)]
        first_data = json.loads(Path(repo._shard_path(repo._shard_for_email(first))).read_text())
        second_data = json.loads(Path(repo._shard_path(repo._shard_for_email(second))).read_text())
        assert first_data == {hash_index_key(first): "user-1"}
        assert second_data == {hash_index_key(second): "user-2"}

    async def test_lookup_loads_only_target_shard(self, test_settings, monkeypatch):
        repo = self._make_repo(test_settings)
        first, second = _emails_in_different_shards()
        await repo.insert(first, "user-1")
        await repo.insert(second, "user-2")

        reads: List[str] = []
        original = repo._read_shard

        async def recording_read(shard):
            reads.append(shard)
            return await original(shard)

        fresh_repo = self._make_repo(test_settings)
        monkeypatch.setattr(fresh_repo, "_read_shard", recording_read)
        assert await fresh_repo.lookup(first) == "user-1"
        assert reads == [fresh_repo._shard_for_email(first)]
        reads.clear()
        assert await fresh_repo.lookup(second) == "user-2"
        assert reads == [fresh_repo._shard_for_email(second)]

    # ----- remove -----

    async def test_remove_existing(self, test_settings):
        repo = self._make_repo(test_settings)
        await repo.insert("dave@example.com", "user-1")
        await repo.remove("dave@example.com")
        assert await repo.lookup("dave@example.com") is None

    async def test_remove_keeps_other_entries(self, test_settings):
        repo = self._make_repo(test_settings)
        await repo.insert("alice@example.com", "user-1")
        await repo.insert("bob@example.com", "user-2")
        await repo.remove("alice@example.com")
        assert await repo.lookup("alice@example.com") is None
        assert await repo.lookup("bob@example.com") == "user-2"

    # ----- all -----

    async def test_all_empty(self, test_settings):
        repo = self._make_repo(test_settings)
        assert await repo.all() == {}

    async def test_all_returns_snapshot(self, test_settings):
        repo = self._make_repo(test_settings)
        await repo.insert("alice@example.com", "user-1")
        await repo.insert("bob@example.com", "user-2")
        snap = await repo.all()
        assert len(snap) == 2
        # Snapshot is a copy: mutating it must not affect the repo
        snap["injected"] = "x"
        snap2 = await repo.all()
        assert "injected" not in snap2

    async def test_all_spans_multiple_shards(self, test_settings):
        repo = self._make_repo(test_settings)
        first, second = _emails_in_different_shards()
        assert repo._shard_for_email(first) != repo._shard_for_email(second)
        await repo.insert(first, "user-1")
        await repo.insert(second, "user-2")
        snap = await repo.all()
        assert snap == {
            hash_index_key(first): "user-1",
            hash_index_key(second): "user-2",
        }

    async def test_all_after_remove(self, test_settings):
        repo = self._make_repo(test_settings)
        await repo.insert("alice@example.com", "user-1")
        await repo.insert("bob@example.com", "user-2")
        await repo.remove("alice@example.com")
        snap = await repo.all()
        assert len(snap) == 1
        # Remaining key is the HMAC-hashed form of bob's email
        assert hash_index_key("bob@example.com") in snap

    # ----- corrupt-JSON tolerance -----

    async def test_lookup_returns_none_on_corrupt_json(self, test_settings):
        """The repository must tolerate a corrupt shard file (return
        None for lookup) rather than raising — the on-disk state is
        inherently racy in a file-based system."""
        repo = self._make_repo(test_settings)
        email = "alice@example.com"
        path = repo._shard_path(repo._shard_for_email(email))
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text("not valid json {", encoding="utf-8")
        assert await repo.lookup(email) is None

    async def test_all_returns_empty_on_corrupt_json(self, test_settings):
        repo = self._make_repo(test_settings)
        email = "alice@example.com"
        path = repo._shard_path(repo._shard_for_email(email))
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text("not valid json {", encoding="utf-8")
        assert await repo.all() == {}

    # ----- legacy single-file migration -----

    async def test_legacy_index_migrated_on_first_read(self, test_settings):
        repo = self._make_repo(test_settings)
        first, second = _emails_in_different_shards()
        legacy = {
            hash_index_key(first): "user-1",
            hash_index_key(second): "user-2",
        }
        legacy_path = Path(repo._legacy_index_path())
        legacy_path.write_text(json.dumps(legacy), encoding="utf-8")

        assert await repo.lookup(first) == "user-1"

        assert not legacy_path.exists()
        assert await repo.lookup(second) == "user-2"
        assert await repo.all() == legacy
        for email in (first, second):
            assert Path(repo._shard_path(repo._shard_for_email(email))).exists()

    async def test_legacy_migration_merges_existing_shard(self, test_settings):
        repo = self._make_repo(test_settings)
        first, second, third = _emails_sharing_shard(3)
        shard = repo._shard_for_email(first)
        assert shard == repo._shard_for_email(second) == repo._shard_for_email(third)

        shard_path = Path(repo._shard_path(shard))
        shard_path.parent.mkdir(parents=True, exist_ok=True)
        shard_path.write_text(json.dumps({hash_index_key(second): "user-2"}), encoding="utf-8")
        Path(repo._legacy_index_path()).write_text(
            json.dumps({hash_index_key(first): "user-1"}), encoding="utf-8"
        )

        assert await repo.all() == {
            hash_index_key(first): "user-1",
            hash_index_key(second): "user-2",
        }
        assert await repo.lookup(third) is None

    async def test_corrupt_legacy_file_removed(self, test_settings):
        repo = self._make_repo(test_settings)
        legacy_path = Path(repo._legacy_index_path())
        legacy_path.write_text("not valid json {", encoding="utf-8")
        assert await repo.lookup("alice@example.com") is None
        assert not legacy_path.exists()


# ---------------------------------------------------------------------------
# Process-wide cache (PERF-002): shared instance + staleness probe
# ---------------------------------------------------------------------------


class TestEmailIndexProcessCache:
    """The repository is shared process-wide through the dependency
    factory and its parsed shard cache is served across requests.
    Reads hit disk only on first load of a shard or when the staleness
    probe interval has elapsed."""

    def _make_repo(self, test_settings) -> FileEmailIndexRepository:
        return FileEmailIndexRepository(settings=test_settings)

    def test_factory_returns_shared_instance(self, test_settings):
        from authglow.repositories.dependencies import get_email_index_repository

        first = get_email_index_repository(settings=test_settings)
        second = get_email_index_repository(settings=test_settings)
        assert isinstance(first, FileEmailIndexRepository)
        assert first is second

    def test_factory_isolates_by_storage_path(self, test_settings, tmp_path):
        from authglow.repositories.dependencies import get_email_index_repository

        other = test_settings.model_copy(update={"storage_path": str(tmp_path / "other-storage")})
        assert get_email_index_repository(settings=test_settings) is not get_email_index_repository(
            settings=other
        )

    async def test_reads_do_not_touch_disk_within_interval(self, test_settings, monkeypatch):
        repo = self._make_repo(test_settings)
        first, second = _emails_sharing_shard(2)
        await repo.insert(first, "user-1")
        # Discover the shard directory once so all() uses the cached set.
        assert len(await repo.all()) == 1

        reads = []
        original = repo._read_shard

        async def counting_read(shard):
            reads.append(shard)
            return await original(shard)

        monkeypatch.setattr(repo, "_read_shard", counting_read)
        assert await repo.lookup(first) == "user-1"
        assert await repo.lookup(second) is None
        assert len(await repo.all()) == 1
        assert reads == []

    async def test_probe_picks_up_foreign_write(self, test_settings):
        from datetime import timedelta

        from authglow.core.datetime import utcnow

        repo = self._make_repo(test_settings)
        first, second = _emails_sharing_shard(2)
        shard = repo._shard_for_email(first)
        await repo.insert(first, "user-1")
        # Warm the shard cache with the "second email absent" state.
        assert await repo.lookup(second) is None

        shard_path = Path(repo._shard_path(shard))
        data = json.loads(shard_path.read_text(encoding="utf-8"))
        data[hash_index_key(second)] = "user-2"
        shard_path.write_text(json.dumps(data), encoding="utf-8")

        # Invisible while the cache is fresh...
        assert await repo.lookup(second) is None

        # ...the next read after the interval re-loads that shard.
        repo._shard_probed_at[shard] = utcnow() - timedelta(seconds=61)
        assert await repo.lookup(second) == "user-2"
        assert await repo.lookup(first) == "user-1"

    async def test_probe_disabled_by_zero_interval(self, test_settings):
        import json
        from datetime import timedelta

        from authglow.core.datetime import utcnow

        settings = test_settings.model_copy(update={"storage_index_refresh_seconds": 0})
        repo = FileEmailIndexRepository(settings=settings)
        first, second = _emails_sharing_shard(2)
        shard = repo._shard_for_email(first)
        await repo.insert(first, "user-1")
        assert await repo.lookup(second) is None

        shard_path = Path(repo._shard_path(shard))
        data = json.loads(shard_path.read_text(encoding="utf-8"))
        data[hash_index_key(second)] = "user-2"
        shard_path.write_text(json.dumps(data), encoding="utf-8")

        repo._shard_probed_at[shard] = utcnow() - timedelta(days=1)
        assert await repo.lookup(second) is None
        assert await repo.lookup(first) == "user-1"

    async def test_probe_failure_keeps_serving_cache(self, test_settings, monkeypatch):
        from datetime import timedelta

        from authglow.core.datetime import utcnow

        repo = self._make_repo(test_settings)
        email = "alice@example.com"
        shard = repo._shard_for_email(email)
        await repo.insert(email, "user-1")

        async def broken_read(target_shard):
            raise OSError("storage unavailable")

        monkeypatch.setattr(repo, "_read_shard", broken_read)
        repo._shard_probed_at[shard] = utcnow() - timedelta(seconds=61)
        # The probe swallows the failure; reads keep being served from
        # the (possibly stale) cache.
        assert await repo.lookup(email) == "user-1"

    async def test_write_merges_foreign_entries(self, test_settings):
        """Read-modify-write starts from the on-disk shard: a signup
        performed by another replica on the same shard is merged, never
        clobbered."""
        repo = self._make_repo(test_settings)
        first, second, third = _emails_sharing_shard(3)
        shard = repo._shard_for_email(first)
        await repo.insert(first, "user-1")

        shard_path = Path(repo._shard_path(shard))
        data = json.loads(shard_path.read_text(encoding="utf-8"))
        data[hash_index_key(second)] = "user-2"
        shard_path.write_text(json.dumps(data), encoding="utf-8")

        await repo.insert(third, "user-3")

        final = json.loads(shard_path.read_text(encoding="utf-8"))
        assert final == {
            hash_index_key(first): "user-1",
            hash_index_key(second): "user-2",
            hash_index_key(third): "user-3",
        }
        # The shared cache reflects the merged state as well.
        assert await repo.lookup(second) == "user-2"


# ---------------------------------------------------------------------------
# Patched-settings construction smoke test
# ---------------------------------------------------------------------------


class TestFileEmailIndexRepositoryWithPatchedSettings:
    def test_constructs_via_get_settings(self, tmp_path):
        """Smoke test: the file-based constructor resolves
        ``get_settings()`` via ``BaseFileRepository``'s binding.
        """
        from unittest.mock import patch

        from cryptography.hazmat.backends import default_backend
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        from authglow.core.config import Settings
        from authglow.core.crypto import encrypt_private_key

        storage_path = str(tmp_path / "data" / "users")
        keys_dir = tmp_path / "keys"
        keys_dir.mkdir(parents=True, exist_ok=True)
        priv_path = str(keys_dir / "private_key.pem")

        private_key = rsa.generate_private_key(
            public_exponent=65537, key_size=2048, backend=default_backend()
        )
        priv_bytes = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        encrypted_priv = encrypt_private_key(
            priv_bytes, secret_key="test-secret-key-for-authglow-testing-32chars!"
        )
        with open(priv_path, "wb") as f:
            f.write(encrypted_priv)

        settings = Settings(
            secret_key="test-secret-key-for-authglow-testing-32chars!",
            storage_path=storage_path,
            storage_backend="file",
            keys_dir=str(keys_dir),
            private_key_path=priv_path,
            public_key_path=str(keys_dir / "public_key.pem"),
        )

        with patch("authglow.repositories.file.base.get_settings", return_value=settings):
            repo = FileEmailIndexRepository()
            assert repo._storage_path == repo._storage_root
