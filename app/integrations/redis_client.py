import hashlib
import json
import logging
from functools import lru_cache

from redis import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.errors import AppError

logger = logging.getLogger(__name__)


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, decode_responses=True,
                          socket_connect_timeout=2, socket_timeout=2)


# All selected seats are acquired together. A stale request cannot release a newer lock.
ACQUIRE = """
for _, key in ipairs(KEYS) do
  local owner = redis.call('GET', key)
  if owner and owner ~= ARGV[1] then return 0 end
end
for _, key in ipairs(KEYS) do
  redis.call('SET', key, ARGV[1], 'PXAT', ARGV[2])
end
return 1
"""
RELEASE = """
for _, key in ipairs(KEYS) do
  if redis.call('GET', key) == ARGV[1] then redis.call('DEL', key) end
end
return 1
"""
RATE = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return count
"""


def lock_keys(show_id, seat_ids) -> list[str]:
    return [f"seat-lock:{{{show_id}}}:{seat_id}" for seat_id in sorted(seat_ids, key=str)]


def acquire_seats(client: Redis, keys: list[str], owner: str, expires_at) -> None:
    try:
        success = client.eval(ACQUIRE, len(keys), *keys, owner, int(expires_at.timestamp() * 1000))
    except RedisError as exc:
        raise AppError(503, "locks_unavailable", "Seat locking is temporarily unavailable") from exc
    if not success:
        raise AppError(409, "seats_held", "One or more seats are held by another customer")


def release_seats(client: Redis, keys: list[str], owner: str) -> None:
    if not keys:
        return
    try:
        client.eval(RELEASE, len(keys), *keys, owner)
    except RedisError:
        logger.warning("seat_lock_release_failed")  # TTL and database checks remain effective.


def rate_limit(client: Redis, category: str, identity: str, limit: int) -> None:
    digest = hashlib.sha256(identity.encode()).hexdigest()
    try:
        count = client.eval(RATE, 1, f"rate:{category}:{digest}", get_settings().rate_window_seconds)
    except RedisError as exc:
        raise AppError(503, "rate_limit_unavailable", "Please try again shortly") from exc
    if count > limit:
        raise AppError(429, "rate_limited", "Too many requests; retry after the rate window")


def catalog_version(client: Redis) -> str | None:
    try:
        return client.get("catalog:version") or "0"
    except RedisError:
        return None


def invalidate_catalog(client: Redis) -> None:
    try:
        client.incr("catalog:version")
    except RedisError:
        logger.warning("catalog_invalidation_failed")


def cache_get(client: Redis, key: str) -> dict | None:
    try:
        raw = client.get(key)
        return json.loads(raw) if raw else None
    except (RedisError, ValueError):
        return None


def cache_set(client: Redis, key: str, value: dict) -> None:
    try:
        client.setex(key, get_settings().cache_ttl_seconds, json.dumps(value))
    except RedisError:
        logger.warning("catalog_cache_write_failed")
