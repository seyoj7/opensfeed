import os
import json
import base64
import binascii
import keyring
from typing import cast
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from playwright.async_api import BrowserContext, StorageState

from database import Sessions

KEYRING_SERVICE = "openfeed"
KEYRING_ACCOUNT = "session-encryption-key"
ENCRYPTED_PREFIX = "v1:"


class SessionManager:
    def __init__(self):
        self.db = Sessions()

    def _key(self, create: bool = False) -> bytes:
        stored = keyring.get_password(KEYRING_SERVICE, KEYRING_ACCOUNT)
        if stored is None:
            if not create:
                raise RuntimeError(
                    "Session encryption key is missing from the OS keyring"
                )
            key = AESGCM.generate_key(bit_length=256)
            keyring.set_password(
                KEYRING_SERVICE, KEYRING_ACCOUNT, base64.b64encode(key).decode("ascii")
            )
            return key
        try:
            key = base64.b64decode(stored, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise RuntimeError(
                "Invalid session encryption key in the OS keyring"
            ) from exc
        if len(key) != 32:
            raise RuntimeError("Invalid session encryption key in the OS keyring")
        return key

    def _encrypt(self, platform: str, state: StorageState) -> str:
        nonce = os.urandom(12)
        ciphertext = AESGCM(self._key(create=True)).encrypt(
            nonce, json.dumps(state).encode("utf-8"), platform.encode("utf-8")
        )
        return ENCRYPTED_PREFIX + base64.b64encode(nonce + ciphertext).decode("ascii")

    def _store(self, platform: str, value: str) -> None:
        self.db.connection.execute(
            "INSERT OR REPLACE INTO sessions (platform, storage_state) VALUES (?, ?)",
            (platform, value),
        )
        self.db.connection.commit()

    async def save(self, platform: str, context: BrowserContext) -> None:
        self._store(platform, self._encrypt(platform, await context.storage_state()))

    def load(self, platform: str) -> StorageState | None:
        row = self.db.connection.execute(
            "SELECT storage_state FROM sessions WHERE platform = ?", (platform,)
        ).fetchone()
        if row is None:
            return None

        value = row[0]
        if value.startswith(ENCRYPTED_PREFIX):
            try:
                payload = base64.b64decode(
                    value[len(ENCRYPTED_PREFIX) :], validate=True
                )
                if len(payload) < 28:
                    raise ValueError("Incomplete encrypted session")
                plaintext = AESGCM(self._key()).decrypt(
                    payload[:12], payload[12:], platform.encode("utf-8")
                )
                return cast(StorageState, json.loads(plaintext))
            except (InvalidTag, ValueError, binascii.Error):
                print(
                    f"Saved {platform} session cannot be decrypted; please log in again"
                )
                return None

        return None

    def exists(self, platform: str) -> bool:
        return self.load(platform) is not None

    def delete(self, platform: str) -> None:
        self.db.connection.execute(
            "DELETE FROM sessions WHERE platform = ?", (platform,)
        )
        self.db.connection.commit()

    def close(self) -> None:
        self.db.close()
