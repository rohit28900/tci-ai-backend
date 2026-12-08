import hashlib
import hmac
import secrets

from anyio import CapacityLimiter, to_thread

# Bound the memory-intensive work and keep it off the async event loop.
password_workers = CapacityLimiter(2)
dummy_hash = "00" * 16 + ":" + "00" * 32


def _derive(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=2**17, r=8, p=1, dklen=32, maxmem=192 * 1024**2
    )


async def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = await to_thread.run_sync(_derive, password, salt, limiter=password_workers)
    return f"{salt.hex()}:{digest.hex()}"


async def verify_password(password: str, encoded: str) -> bool:
    salt, expected = encoded.split(":", 1)
    digest = await to_thread.run_sync(_derive, password, bytes.fromhex(salt), limiter=password_workers)
    return hmac.compare_digest(digest, bytes.fromhex(expected))
