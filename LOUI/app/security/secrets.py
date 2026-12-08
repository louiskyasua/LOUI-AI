"""Environment and OS keyring secret management with zero-leak guarantees."""

from __future__ import annotations

import os
from pathlib import Path
from typing import ClassVar

from dotenv import load_dotenv

from app.security.redaction import mask_secret


class SecretManager:
    """Reads API keys and credentials from environment variables or Windows Credential Manager.

    Never persists secrets to YAML/JSON config files or prints them in logs/reprs.
    """

    SERVICE_NAME: ClassVar[str] = "ProjectLOUI"
    KNOWN_SECRET_NAMES: ClassVar[tuple[str, ...]] = ("OPENAI_API_KEY",)

    def __init__(self, env_file: Path | None = None, load_env: bool = True) -> None:
        self._env_file = env_file
        if load_env and env_file is not None and env_file.exists():
            # Existing OS environment variables always take precedence over .env
            load_dotenv(dotenv_path=env_file, override=False)

    def get_secret(self, name: str, allow_keyring: bool = True) -> str | None:
        """Retrieve a secret by name from os.environ or fallback keyring."""
        env_val = os.environ.get(name)
        if env_val and env_val.strip():
            return env_val.strip()

        if allow_keyring:
            try:
                import keyring

                kr_val = keyring.get_password(self.SERVICE_NAME, name)
                if kr_val and kr_val.strip():
                    return kr_val.strip()
            except Exception:
                # Keyring backend unavailable or locked; treat as unset cleanly.
                return None

        return None

    def has_secret(self, name: str) -> bool:
        """Return True if a non-empty secret exists for the given name."""
        return self.get_secret(name) is not None

    def get_masked_preview(self, name: str) -> str:
        """Return a safe masked preview suitable for UI status displays."""
        return mask_secret(self.get_secret(name))

    def set_secret_in_keyring(self, name: str, value: str) -> bool:
        """Store a secret in Windows Credential Manager (never in config files)."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(f"Cannot store an empty value for secret '{name}'.")
        import keyring

        keyring.set_password(self.SERVICE_NAME, name, cleaned)
        return True

    def delete_secret_from_keyring(self, name: str) -> bool:
        """Remove a secret from Windows Credential Manager if present."""
        try:
            import keyring

            keyring.delete_password(self.SERVICE_NAME, name)
            return True
        except Exception:
            return False

    def get_registered_secrets(self, extra_names: tuple[str, ...] = ()) -> list[str]:
        """Return currently populated secret values for active log redaction."""
        names = (*self.KNOWN_SECRET_NAMES, *extra_names)
        values: list[str] = []
        for name in dict.fromkeys(names):
            val = self.get_secret(name, allow_keyring=False)
            if val:
                values.append(val)
        return values

    def __repr__(self) -> str:
        present = [name for name in self.KNOWN_SECRET_NAMES if self.has_secret(name)]
        return f"<SecretManager configured_keys={present}>"
