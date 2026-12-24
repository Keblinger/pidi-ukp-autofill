"""Pure-Python RFC 8032 Ed25519 signing and verification using stdlib only."""

from __future__ import annotations

import hashlib
import os

_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)
_IDENTITY = (0, 1, 1, 0)


def _inv(z: int) -> int:
    return pow(z, _P - 2, _P)


def _recover_x(y: int, sign: int) -> int | None:
    if y >= _P:
        return None
    y2 = (y * y) % _P
    denom = (_D * y2 + 1) % _P
    x2 = ((y2 - 1) * _inv(denom)) % _P
    if x2 == 0:
        return 0 if sign == 0 else None
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = (x * _I) % _P
    if (x * x - x2) % _P != 0:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


_BY = (4 * _inv(5)) % _P
_BX = _recover_x(_BY, 0)
assert _BX is not None
_BASE = (_BX, _BY, 1, (_BX * _BY) % _P)


def _point_add(
    p1: tuple[int, int, int, int], p2: tuple[int, int, int, int]
) -> tuple[int, int, int, int]:
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = ((y1 - x1) * (y2 - x2)) % _P
    b = ((y1 + x1) * (y2 + x2)) % _P
    c = (2 * t1 * t2 * _D) % _P
    d = (2 * z1 * z2) % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _point_mul(s: int, p: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    q = _IDENTITY
    addend = p
    k = s
    while k > 0:
        if k & 1:
            q = _point_add(q, addend)
        addend = _point_add(addend, addend)
        k >>= 1
    return q


def _point_compress(p: tuple[int, int, int, int]) -> bytes:
    x, y, z, _ = p
    z_inv = _inv(z)
    x_aff = (x * z_inv) % _P
    y_aff = (y * z_inv) % _P
    return (y_aff | ((x_aff & 1) << 255)).to_bytes(32, "little")


def _point_decompress(data: bytes) -> tuple[int, int, int, int] | None:
    if len(data) != 32:
        return None
    y = int.from_bytes(data, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, (x * y) % _P)


def _point_equal(p1: tuple[int, int, int, int], p2: tuple[int, int, int, int]) -> bool:
    x1, y1, z1, _ = p1
    x2, y2, z2, _ = p2
    return (x1 * z2 - x2 * z1) % _P == 0 and (y1 * z2 - y2 * z1) % _P == 0


def _secret_expand(seed: bytes) -> tuple[int, bytes]:
    if len(seed) != 32:
        raise ValueError("Ed25519 seed harus tepat 32 byte.")
    h = bytearray(hashlib.sha512(seed).digest())
    h[0] &= 248
    h[31] &= 127
    h[31] |= 64
    scalar = int.from_bytes(h[:32], "little")
    return scalar, bytes(h[32:])


def public_key_from_seed(seed: bytes) -> bytes:
    """Derive the 32-byte Ed25519 public key from a 32-byte seed."""
    scalar, _ = _secret_expand(seed)
    return _point_compress(_point_mul(scalar, _BASE))


def generate_keypair() -> tuple[bytes, bytes]:
    """Generate a new random (seed_32, public_key_32) Ed25519 keypair."""
    seed = os.urandom(32)
    return seed, public_key_from_seed(seed)


def sign(seed: bytes, message: bytes) -> bytes:
    """Sign message with a 32-byte Ed25519 seed and return a 64-byte signature."""
    scalar, prefix = _secret_expand(seed)
    pub = _point_compress(_point_mul(scalar, _BASE))
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % _L
    r_bytes = _point_compress(_point_mul(r, _BASE))
    h = int.from_bytes(hashlib.sha512(r_bytes + pub + message).digest(), "little") % _L
    s = (r + h * scalar) % _L
    return r_bytes + s.to_bytes(32, "little")


def verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """Verify an RFC 8032 Ed25519 signature. Returns False on any invalid input."""
    try:
        if (
            not isinstance(public_key, (bytes, bytearray))
            or not isinstance(message, (bytes, bytearray))
            or not isinstance(signature, (bytes, bytearray))
        ):
            return False
        if len(public_key) != 32 or len(signature) != 64:
            return False
        a_point = _point_decompress(bytes(public_key))
        r_point = _point_decompress(bytes(signature[:32]))
        if a_point is None or r_point is None:
            return False
        s = int.from_bytes(signature[32:], "little")
        if s >= _L:
            return False
        k = (
            int.from_bytes(
                hashlib.sha512(bytes(signature[:32]) + bytes(public_key) + bytes(message)).digest(),
                "little",
            )
            % _L
        )
        lhs = _point_mul(8, _point_mul(s, _BASE))
        rhs = _point_mul(8, _point_add(r_point, _point_mul(k, a_point)))
        return _point_equal(lhs, rhs)
    except Exception:
        return False
