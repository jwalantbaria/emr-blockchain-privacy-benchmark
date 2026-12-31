"""Experimental category-specific AES-GCM encryption.
Trial keys are generated locally and may be retained using the isolated Windows DPAPI store.
Research prototype only; not a production healthcare security system.
"""
import base64
import json
import math
import secrets


def to_json_bytes(obj: dict) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def from_json_bytes(payload: bytes) -> dict:
    return json.loads(payload.decode("utf-8"))


def _encode_bytes(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _decode_bytes(data: str) -> bytes:
    return base64.b64decode(data, validate=True)


KEY_BYTES = {"personal": 32, "treatment": 24, "history": 16}


def _validated_cipher_key(category: str, keys: dict) -> bytes:
    expected = KEY_BYTES[category]
    if set(keys) != {"cipher"} or not isinstance(keys["cipher"], bytes) or len(keys["cipher"]) != expected:
        raise ValueError("Invalid AES key for category")
    return keys["cipher"]


def create_key(category: str) -> dict:
    return {"cipher": secrets.token_bytes(KEY_BYTES[category])}


def encrypt_record(category: str, plain: bytes, keys: dict) -> bytes:
    from Crypto.Cipher import AES

    key = _validated_cipher_key(category, keys)
    nonce = secrets.token_bytes(12)
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce, mac_len=16)
    encrypted, tag = cipher.encrypt_and_digest(plain)
    envelope = {"algorithm": f"AES-{KEY_BYTES[category]*8}-GCM", "nonce": _encode_bytes(nonce),
                "ciphertext": _encode_bytes(encrypted), "tag": _encode_bytes(tag)}
    return to_json_bytes(envelope)


def decrypt_record(category: str, payload: bytes, keys: dict) -> bytes:
    from Crypto.Cipher import AES

    key = _validated_cipher_key(category, keys)
    envelope = from_json_bytes(payload)
    expected = f"AES-{KEY_BYTES[category]*8}-GCM"
    if envelope["algorithm"] != expected:
        raise ValueError("Wrong encryption algorithm")
    nonce, tag = _decode_bytes(envelope["nonce"]), _decode_bytes(envelope["tag"])
    if len(nonce) != 12 or len(tag) != 16:
        raise ValueError("Invalid AES-GCM nonce or tag length")
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce, mac_len=16)
    return cipher.decrypt_and_verify(_decode_bytes(envelope["ciphertext"]), tag)


def laplace_noise(scale: float) -> float:
    """Inverse-CDF Laplace sample with system CSPRNG (prototype only).
    Finite-precision numerical effects are not formally audited for DP.
    """
    if not (math.isfinite(scale) and scale > 0):
        raise ValueError("scale must be positive finite")
    u = secrets.randbits(53) / (1 << 53) - 0.5
    # u=-.5 is possible at min grid; avoid log(0) while maintaining finite output.
    u = max(-0.5 + 2**-53, min(0.5 - 2**-53, u))
    return -scale * math.copysign(math.log1p(-2 * abs(u)), u)


def noisy_count(exact: int, epsilon: float, sensitivity: float = 1.0) -> tuple[float,float]:
    if epsilon <= 0 or sensitivity <= 0:
        raise ValueError("Require epsilon>0 and sensitivity>0")
    noise = laplace_noise(sensitivity / epsilon)
    return float(exact) + noise, noise
