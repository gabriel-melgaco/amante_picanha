from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings


class MelhorEnvioTokenError(Exception):
    """Safe token encryption/decryption failure without secret material."""


def _keys():
    raw = getattr(settings, "MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS", [])
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, (list, tuple)) or not raw:
        raise MelhorEnvioTokenError("Chaves de criptografia ausentes.")
    keys = []
    for value in raw:
        if not isinstance(value, str) or not value.strip():
            raise MelhorEnvioTokenError("Chave de criptografia inválida.")
        key = value.strip()
        try:
            keys.append(Fernet(key.encode("ascii")))
        except Exception:
            raise MelhorEnvioTokenError(
                "Chave de criptografia inválida."
            ) from None
    return keys


def _multifernet():
    return MultiFernet(_keys())


def encrypt_token(value):
    if not isinstance(value, str) or not value.strip():
        raise MelhorEnvioTokenError("Token inválido.")
    try:
        return _multifernet().encrypt(value.encode("utf-8")).decode("ascii")
    except MelhorEnvioTokenError:
        raise
    except Exception:
        raise MelhorEnvioTokenError("Falha ao cifrar token.") from None


def decrypt_token(value):
    if not isinstance(value, str) or not value:
        raise MelhorEnvioTokenError("Token inválido.")
    try:
        plaintext = _multifernet().decrypt(value.encode("ascii"))
        return plaintext.decode("utf-8")
    except Exception:
        raise MelhorEnvioTokenError("Falha ao decifrar token.") from None
