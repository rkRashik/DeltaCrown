"""Bounded access to the private object store (OL-10, hardened in OL-12).

Incident evidence (Render, 8 Nov): unbounded concurrent S3 reads against Supabase Storage filled the
10-connection pool ("Connection pool is full"), media requests took 2.5-24 s, and the health probe timed
out behind them. Every origin read needs a lease from one process-wide budget; a request that cannot get one
within a few seconds is shed with a fast 503 + Retry-After instead of piling up threads and memory.

OL-12 production finding: a burst of cancelled requests left every lease unreleased (a response dropped by a
disconnected client is only finalised by the garbage collector, which an idle service does not run), so all
media returned the "busy" 503 until restart. Therefore:
  * a lease can never be held longer than MAX_HOLD_SECONDS: expired leases are reclaimed by the next acquirer,
    independent of garbage collection (a late release of a reclaimed lease is a no-op);
  * small immutable derivatives are read completely under the lease and released at once (no streaming
    lifecycle at all), and recently served ones come from a small bounded in-memory cache without any origin
    read.
Nothing here weakens authorization: leases and the cache are used only after the caller has authorized the record.
"""
import hashlib
import logging
import os
import tempfile
import threading
import time
import weakref
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger(__name__)

SLOTS = max(1, int(os.getenv("MEDIA_ORIGIN_CONCURRENCY", "3")))  # originals, streamed to the client
SMALL_SLOTS = max(1, int(os.getenv("MEDIA_ORIGIN_SMALL_CONCURRENCY", "8")))  # derivative requests (auth + small read)
WAIT_SECONDS = float(os.getenv("MEDIA_ORIGIN_WAIT_SECONDS", "5"))
MAX_HOLD_SECONDS = float(os.getenv("MEDIA_ORIGIN_MAX_HOLD_SECONDS", "45"))
SMALL_WAIT_SECONDS = float(os.getenv("MEDIA_ORIGIN_SMALL_WAIT_SECONDS", "10"))  # a cold page fetches ~50 at once
MAX_WAITERS = 24  # beyond this, shed immediately: waiting requests each hold a thread
SMALL_MAX_WAITERS = 64
CHUNK = 256 * 1024  # fewer thread hops per image than 64 KiB
SMALL_OBJECT_BYTES = 768 * 1024  # derivatives are read whole up to this size (they are ~10-300 KiB)

pool = ThreadPoolExecutor(max_workers=SLOTS, thread_name_prefix="media-origin")
_slots = threading.BoundedSemaphore(SLOTS)
_small_slots = threading.BoundedSemaphore(SMALL_SLOTS)  # SLOTS + SMALL_SLOTS (11) fits the S3 pool of 12
_lock = threading.Lock()
_waiting = {False: 0, True: 0}  # requests currently waiting for a slot, per budget
_active = {}  # id(cell) -> cell, for the leases currently holding a slot


class Lease:
    """One origin slot; releasing twice is harmless and a garbage-collected lease frees its slot too."""

    def __init__(self, sem=None):
        self._cell = [False, time.monotonic(), sem or _slots]  # [released, taken_at, semaphore]
        with _lock:
            _active[id(self._cell)] = self._cell
        weakref.finalize(self, _release_once, self._cell)

    def release(self):
        _release_once(self._cell)


def _release_once(cell):
    with _lock:
        if cell[0]:
            return
        cell[0] = True
        _active.pop(id(cell), None)
    cell[2].release()


def _reap():
    """Reclaim slots whose holder is gone (cancelled request, dropped response): bounded hold, no GC needed."""
    now, expired = time.monotonic(), []
    with _lock:
        for key, cell in list(_active.items()):
            if now - cell[1] > MAX_HOLD_SECONDS and not cell[0]:
                expired.append(cell)
    for cell in expired:
        log.warning("media origin lease reclaimed after %ss", int(MAX_HOLD_SECONDS))
        _release_once(cell)


def acquire(small=False):
    """Blocking (call from a sync request thread). A Lease, or None when the origin budget is exhausted.

    `small=True` is for objects read completely and released at once (derivatives): a separate, larger budget.
    """
    sem = _small_slots if small else _slots
    with _lock:
        if _waiting[small] >= (SMALL_MAX_WAITERS if small else MAX_WAITERS):
            return None
        _waiting[small] += 1
    try:
        deadline = time.monotonic() + (SMALL_WAIT_SECONDS if small else WAIT_SECONDS)
        while True:
            _reap()
            left = deadline - time.monotonic()
            if sem.acquire(timeout=max(0.0, min(1.0, left))):
                return Lease(sem)
            if left <= 1.0:
                return None
    finally:
        with _lock:
            _waiting[small] -= 1


# --- provider-outage breaker ---------------------------------------------------------------------------------
# Supabase quota restriction (HTTP 402/403 from storage) fails every read. Without a breaker each page view re-hits
# the dead origin once per image. After a real provider failure the origin is skipped for BREAKER_SECONDS and media
# degrades to placeholders. MEDIA_ORIGIN_DEGRADED=1 forces this state (kill switch, no deploy needed to undo).
BREAKER_SECONDS = float(os.getenv("MEDIA_ORIGIN_BREAKER_SECONDS", "120"))
_open_until = 0.0


def is_open():
    return os.getenv("MEDIA_ORIGIN_DEGRADED") == "1" or time.monotonic() < _open_until


UPLOAD_UNAVAILABLE = (
    "File uploads are temporarily unavailable. Your score and notes are not affected: "
    "send the screenshot to the organizer on Messenger, or paste a link instead."
)


def is_provider_error(exc):
    """Quota/billing/outage or connectivity failures only. A missing key (404), a bad request (400) or a bug in our
    own code must never switch media off for everyone."""
    from boto3.exceptions import S3UploadFailedError
    from botocore.exceptions import ClientError, ConnectionError, EndpointConnectionError, HTTPClientError
    if isinstance(exc, ClientError):
        status = exc.response.get('ResponseMetadata', {}).get('HTTPStatusCode')
        return status in (402, 403, 429) or (isinstance(status, int) and status >= 500)
    return isinstance(exc, (S3UploadFailedError, ConnectionError, EndpointConnectionError, HTTPClientError))


def trip():
    """Call only on a provider failure (not on 404 or local back-pressure)."""
    global _open_until
    if not is_open():
        log.warning("media origin unavailable: serving placeholders for %ss", int(BREAKER_SECONDS))
    _open_until = time.monotonic() + BREAKER_SECONDS


# --- tiny bounded cache for immutable derivative bytes -------------------------------------------------------
CACHE_BYTES = int(os.getenv("MEDIA_DERIVATIVE_CACHE_BYTES", str(6 * 1024 * 1024)))  # well under the 512 MiB budget
CACHE_ENTRY_MAX = 256 * 1024
_cache = OrderedDict()
_cache_size = 0
_cache_lock = threading.Lock()


# Second tier on the instance's local disk: each derivative leaves the object store (egress) once per instance
# start instead of whenever it drops out of the small memory tier. Same safety: authorization runs before any
# lookup, and the key embeds the record id and content version. The disk is ephemeral; a restart starts empty.
DISK_DIR = os.getenv("MEDIA_DERIVATIVE_DISK_DIR") or os.path.join(tempfile.gettempdir(), "ownlobby-derivatives")
DISK_BYTES = int(os.getenv("MEDIA_DERIVATIVE_DISK_BYTES", str(256 * 1024 * 1024)))
_disk_used = None  # bytes on disk, measured on first use
_disk_lock = threading.Lock()


def _disk_path(key):
    return os.path.join(DISK_DIR, hashlib.sha256(key.encode()).hexdigest() + ".webp")


def _disk_get(key):
    if DISK_BYTES <= 0:
        return None
    try:
        with open(_disk_path(key), "rb") as fh:
            return fh.read()
    except OSError:
        return None


def _disk_put(key, data):
    """Best effort: a full or read-only disk only means the next read goes to the object store again."""
    global _disk_used
    if DISK_BYTES <= 0 or len(data) > SMALL_OBJECT_BYTES:
        return
    try:
        os.makedirs(DISK_DIR, exist_ok=True)
        path = _disk_path(key)
        tmp = f"{path}.{threading.get_ident()}.tmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
        with _disk_lock:
            if _disk_used is None:
                _disk_used = sum(e.stat().st_size for e in os.scandir(DISK_DIR) if e.is_file())
            else:
                _disk_used += len(data)
            if _disk_used > DISK_BYTES:  # drop the oldest files until 80% full
                files = sorted((e for e in os.scandir(DISK_DIR) if e.is_file()), key=lambda e: e.stat().st_mtime)
                _disk_used = sum(e.stat().st_size for e in files)
                for entry in files:
                    if _disk_used <= DISK_BYTES * 0.8:
                        break
                    size = entry.stat().st_size
                    os.remove(entry.path)
                    _disk_used -= size
    except OSError:
        log.debug("derivative disk cache write skipped", exc_info=True)


def cache_get(key):
    with _cache_lock:
        data = _cache.get(key)
        if data is not None:
            _cache.move_to_end(key)
            return data
    data = _disk_get(key)
    if data is not None:
        _memory_put(key, data)
    return data


def cache_put(key, data):
    """Keys embed the record id and the content version, so an entry can never become wrong, only unused."""
    _memory_put(key, data)
    _disk_put(key, data)


def _memory_put(key, data):
    global _cache_size
    if len(data) > CACHE_ENTRY_MAX or CACHE_BYTES <= 0:
        return
    with _cache_lock:
        old = _cache.pop(key, None)
        if old is not None:
            _cache_size -= len(old)
        _cache[key] = data
        _cache_size += len(data)
        while _cache_size > CACHE_BYTES and _cache:
            _, dropped = _cache.popitem(last=False)
            _cache_size -= len(dropped)


_storage_warmed = False


def warm_storage():
    """Build the private S3 client once at boot (local work, no network call). Otherwise the first burst after a
    deploy makes every concurrent request thread construct its own boto3 session on a 0.15 vCPU instance."""
    global _storage_warmed
    if _storage_warmed:
        return
    _storage_warmed = True
    try:
        from django.core.files.storage import storages
        storage = storages["private_media"]
        getattr(storage, "bucket", None)
    except Exception:  # not configured (legacy/local mode): nothing to warm
        log.debug("media storage warm-up skipped", exc_info=True)


# --- deterministic release when a client goes away -------------------------------------------------------------
# Production (Python 3.11, Daphne): abandoned streaming responses of full-size originals held their lease until the
# 45 s reaper, so a browser that aborted a page load shed other originals with 503 for most of a minute. The ASGI
# wrapper (deltacrown/fast_health.py) runs these cleanups the moment the client disconnects and again when the
# request ends, whichever comes first; each cleanup is idempotent.
_CLEANUP_KEY = "ownlobby.media_cleanups"


def register_cleanup(scope, fn):
    """Attach `fn` (idempotent) to the ASGI scope of the request being served; no-op without a scope."""
    if isinstance(scope, dict):
        scope.setdefault(_CLEANUP_KEY, []).append(fn)


def run_cleanups(scope):
    """Run and clear a scope's cleanups off the event loop (closing a half-read body can wait for a socket)."""
    fns = scope.pop(_CLEANUP_KEY, None) if isinstance(scope, dict) else None
    for fn in fns or ():
        threading.Thread(target=_safe, args=(fn,), name="media-origin-cleanup", daemon=True).start()


def _safe(fn):
    try:
        fn()
    except Exception:
        log.debug("media cleanup failed", exc_info=True)
