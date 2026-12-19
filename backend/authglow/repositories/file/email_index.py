"""File-system-backed repository for the email -> user_id index.

On-disk layout (relative to ``settings.storage_path``):

* ``<storage>/email_index/<shard>.json`` — sharded flat dicts mapping
  ``hash_index_key(email)`` to ``user_id``. ``<shard>`` is the first
  two hex characters of the HMAC key (256 buckets), so a write touches
  only one bucket file instead of rewriting the whole index (PERF-007).
* ``<storage>/email_index.json`` — legacy single-file layout from
  before PERF-007. Migrated lazily into shards on first access, then
  removed.
* ``hash_index_key`` lives in ``authglow.core.crypto`` and HMAC-SHA256s
  the lower-cased email — plaintext email is never written to disk.

This repository implements :class:`EmailIndexRepository` with
``lookup`` / ``insert`` / ``remove`` / ``all`` semantics. The caller
(``UserStorage``) is expected to lower-case the email **before** calling
the repository (the File implementation does not duplicate the
lower-casing, to avoid surprising the service layer's invariant that
``email.lower()`` is the canonical form).

The in-memory shard cache lives for the lifetime of the process (via
``authglow.repositories.file.index_registry``), not the request:
``lookup`` and ``all`` are served from it and each shard is re-validated
against the file at most once per ``settings.storage_index_refresh_seconds``
(staleness probe). ``insert`` and ``remove`` start from current on-disk
content for the target shard so entries written by another replica are
merged, never lost, then update the shared cache (write-through).
Concurrency is delegated to the service layer (``UserStorage`` holds
``named_lock("email_index")`` around multi-step operations like
``create_user`` and ``update_email``); the repository methods are
single-shot and do not acquire locks themselves.

The sharding is an internal detail of the File backend: other backends
(SQL) implement the same protocol as a no-op delegating to a native
unique constraint on the user table, so no service-layer change is
needed when a database backend is added.
"""

from datetime import datetime
from typing import Dict, Optional, Set

import structlog

from authglow.core.config import Settings
from authglow.core.crypto import hash_index_key
from authglow.core.datetime import utcnow
from authglow.repositories.file.base import BaseFileRepository
from authglow.repositories.protocols import EmailIndexRepository

_probe_log = structlog.get_logger("authglow.storage")


class FileEmailIndexRepository(BaseFileRepository, EmailIndexRepository):
    """File-backed implementation of :class:`EmailIndexRepository`.

    Stores the index as sharded JSON objects under
    ``<storage>/email_index/<shard>.json`` mapping
    ``hash_index_key(email)`` -> ``user_id``. ``<shard>`` is the first
    two hex characters of the key, so a write only rewrites one of 256
    files instead of the whole index.

    Reads are served from a per-shard in-memory cache; each shard is
    re-validated against disk at most once per probe interval.
    ``insert`` / ``remove`` are write-through and read-modify-write
    only the target shard's file, so foreign entries on other shards
    (and on the same shard) are preserved.
    """

    _SHARD_COUNT = 256

    def __init__(self, settings: Optional[Settings] = None) -> None:
        """Initialise the repository with an empty lazy shard cache.

        No I/O happens here — shards are read on first access and the
        legacy file (if any) is migrated lazily, so constructing (and
        sharing) the instance stays cheap and event-loop agnostic.
        """
        super().__init__(settings=settings, subdir=".")
        # The index directory lives at the storage root, alongside the
        # user files and the federated-identity index (pre-refactor
        # layout). Collapse the "." subdir back to the root so paths
        # never leak "./" segments.
        self._storage_path = self._storage_root
        self._shard_cache: Dict[str, Dict[str, str]] = {}
        self._shard_probed_at: Dict[str, datetime] = {}
        self._known_shards: Optional[Set[str]] = None
        self._shards_listed_at: Optional[datetime] = None
        self._migrated: bool = False

    # ------------------------------------------------------------------
    # Path helpers
    # ------------------------------------------------------------------

    def _shard_dir(self) -> str:
        """Return the directory that holds the shard files."""
        return f"{self._storage_root}/email_index"

    def _shard_path(self, shard: str) -> str:
        """Return the on-disk path for *shard* (two-hex prefix)."""
        return f"{self._shard_dir()}/{shard}.json"

    def _legacy_index_path(self) -> str:
        """Return the pre-PERF-007 single-file index path."""
        return f"{self._storage_root}/email_index.json"

    def _shard_for_key(self, key: str) -> str:
        """Return the shard name for an HMAC index key."""
        return key[:2]

    def _shard_for_email(self, email: str) -> str:
        """Return the shard name for *email*."""
        return self._shard_for_key(hash_index_key(email))

    # ------------------------------------------------------------------
    # I/O primitives
    # ------------------------------------------------------------------

    async def _read_shard(self, shard: str) -> Dict[str, str]:
        """Read one shard file. Returns ``{}`` on missing or corrupt
        JSON."""
        data = await self._read_json(self._shard_path(shard))
        if not isinstance(data, dict):
            return {}
        return data

    async def _write_shard(self, shard: str, index: Dict[str, str]) -> None:
        """Write one shard file atomically where the backend supports it."""
        await self._write_json_atomic(self._shard_path(shard), index)

    # ------------------------------------------------------------------
    # Legacy single-file migration
    # ------------------------------------------------------------------

    async def _ensure_migrated(self) -> None:
        """Migrate the legacy ``email_index.json`` into shards once.

        Idempotent and crash-tolerant: every shard is rewritten before
        the legacy file is deleted, and a retry merges the legacy
        entries into whatever is already on disk.
        """
        if self._migrated:
            return

        legacy_path = self._legacy_index_path()
        legacy = await self._read_json(legacy_path)
        if isinstance(legacy, dict) and legacy:
            by_shard: Dict[str, Dict[str, str]] = {}
            for key, value in legacy.items():
                if not isinstance(key, str) or not isinstance(value, str):
                    continue
                by_shard.setdefault(self._shard_for_key(key), {})[key] = value
            for shard, entries in by_shard.items():
                current = await self._read_shard(shard)
                current.update(entries)
                await self._write_shard(shard, current)
                self._shard_cache[shard] = current
                self._shard_probed_at[shard] = utcnow()
                self._note_shard(shard)

        if await self._exists(legacy_path):
            await self._delete(legacy_path)
        self._migrated = True

    # ------------------------------------------------------------------
    # Cache management
    # ------------------------------------------------------------------

    def _probe_interval_seconds(self) -> int:
        """Probe interval from settings; anything that is not an int
        (e.g. auto-created attributes on a MagicMock settings in
        tests) means "probe disabled" — the same fail-tolerant
        convention as ``_resolve_backend_name``."""
        interval = getattr(self._settings, "storage_index_refresh_seconds", 0)
        return interval if isinstance(interval, int) else 0

    def _note_shard(self, shard: str) -> None:
        """Track a shard in the discovered set when it is already known."""
        if self._known_shards is not None:
            self._known_shards.add(shard)

    async def _shard_names(self) -> Set[str]:
        """Return the set of existing shard names, with interval caching."""
        interval = self._probe_interval_seconds()
        now = utcnow()
        needs_list = self._known_shards is None or (
            interval > 0
            and (
                self._shards_listed_at is None
                or (now - self._shards_listed_at).total_seconds() >= interval
            )
        )
        if not needs_list:
            return set(self._known_shards or set())

        try:
            paths = await self._glob(f"{self._shard_dir()}/*.json")
        except Exception:
            _probe_log.warning("index_shard_list_failed", index=self._shard_dir(), exc_info=True)
            return set(self._known_shards or set())

        names: Set[str] = set()
        for path in paths:
            filename = str(path).rsplit("/", 1)[-1]
            if filename.endswith(".json"):
                shard = filename[: -len(".json")]
                if len(shard) == 2:
                    names.add(shard)
        self._known_shards = names
        self._shards_listed_at = now
        return set(names)

    async def _load_shard_cached(self, shard: str) -> Dict[str, str]:
        """Return the cached shard, loading or probing disk as needed.

        Loads on first access; afterwards serves from memory and
        re-validates that shard against the file only once the probe
        interval has elapsed. Probe I/O failures are logged and
        swallowed — reads keep being served from the (possibly stale)
        cache and the probe retries after one full new interval.
        """
        await self._ensure_migrated()
        cached = self._shard_cache.get(shard)
        if cached is None:
            data = await self._read_shard(shard)
            self._shard_cache[shard] = data
            self._shard_probed_at[shard] = utcnow()
            self._note_shard(shard)
            return data

        interval = self._probe_interval_seconds()
        if interval <= 0:
            return cached
        last = self._shard_probed_at.get(shard)
        if last is not None and (utcnow() - last).total_seconds() < interval:
            return cached

        # Consume the interval before the I/O (same reasoning as
        # CachedRootIndexRepository: no await between check and stamp).
        self._shard_probed_at[shard] = utcnow()
        try:
            fresh = await self._read_shard(shard)
        except Exception:
            _probe_log.warning("index_probe_failed", index=f"{shard}.json", exc_info=True)
            return cached
        if fresh != cached:
            _probe_log.info("index_reloaded_after_foreign_change", index=f"{shard}.json")
            self._shard_cache[shard] = fresh
            return fresh
        return cached

    async def _load_shard_fresh(self, shard: str) -> Dict[str, str]:
        """Re-read one shard from disk for read-modify-write paths.

        Mutations must start from the current on-disk content so
        entries written by other processes survive the merge.
        """
        await self._ensure_migrated()
        data = await self._read_shard(shard)
        self._shard_probed_at[shard] = utcnow()
        return data

    # ------------------------------------------------------------------
    # Protocol: lookup
    # ------------------------------------------------------------------

    async def lookup(self, email: str) -> Optional[str]:
        """Return the user_id mapped to *email*, or ``None``.

        Reads from the in-memory shard cache (loaded from disk on first
        access to that shard, refreshed by the staleness probe).
        """
        key = hash_index_key(email)
        index = await self._load_shard_cached(self._shard_for_key(key))
        return index.get(key)

    # ------------------------------------------------------------------
    # Protocol: insert
    # ------------------------------------------------------------------

    async def insert(self, email: str, user_id: str) -> None:
        """Insert a new ``email -> user_id`` mapping.

        Only the target shard file is rewritten; read-modify-write
        starts from the current on-disk shard content so foreign
        entries on the same shard are merged. Overwrites an existing
        mapping for the same key — the service layer performs the
        duplicate check before calling.
        """
        key = hash_index_key(email)
        shard = self._shard_for_key(key)
        index = dict(await self._load_shard_fresh(shard))
        index[key] = user_id
        await self._write_shard(shard, index)
        self._shard_cache[shard] = index
        self._note_shard(shard)

    # ------------------------------------------------------------------
    # Protocol: remove
    # ------------------------------------------------------------------

    async def remove(self, email: str) -> None:
        """Remove the mapping for *email*. No-op if absent.

        Only the target shard file is rewritten; read-modify-write
        starts from the current on-disk shard content and updates the
        shared cache (write-through).
        """
        key = hash_index_key(email)
        shard = self._shard_for_key(key)
        index = dict(await self._load_shard_fresh(shard))
        if key not in index:
            self._shard_cache[shard] = index
            return
        index.pop(key, None)
        await self._write_shard(shard, index)
        self._shard_cache[shard] = index
        self._note_shard(shard)

    # ------------------------------------------------------------------
    # Protocol: all
    # ------------------------------------------------------------------

    async def all(self) -> Dict[str, str]:
        """Return a snapshot of the entire index across all shards."""
        await self._ensure_migrated()
        merged: Dict[str, str] = {}
        for shard in sorted(await self._shard_names()):
            merged.update(await self._load_shard_cached(shard))
        return merged
