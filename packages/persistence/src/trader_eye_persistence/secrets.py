"""Read runtime secrets from environment variables or mounted secret files."""
from __future__ import annotations

from pathlib import Path
from typing import Mapping


def read_secret_setting(
    environment: Mapping[str, str],
    variable_name: str,
    file_variable_name: str,
) -> str:
    """Read one secret, refusing ambiguous inline+file configuration."""
    inline_value = environment.get(variable_name, "").strip()
    file_path = environment.get(file_variable_name, "").strip()
    if inline_value and file_path:
        raise ValueError(
            f"configure either {variable_name} or {file_variable_name}, not both"
        )
    if not file_path:
        return inline_value
    try:
        value = Path(file_path).read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise RuntimeError(f"secret file configured by {file_variable_name} cannot be read") from exc
    if not value:
        raise RuntimeError(f"secret file configured by {file_variable_name} is empty")
    return value
