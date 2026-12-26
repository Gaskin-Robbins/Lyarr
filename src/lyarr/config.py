import math
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    library: Path
    output: Path
    data: Path
    ollama_url: str = ""
    ollama_model: str = "qwen3:8b"
    abs_url: str = ""
    abs_token: str = ""
    abs_library_id: str = ""
    ollama_timeout: float = 900

    @classmethod
    def from_env(cls, env=os.environ) -> "Settings":
        ollama_timeout = float(env.get("LYARR_OLLAMA_TIMEOUT") or 900)
        if not (math.isfinite(ollama_timeout) and ollama_timeout > 0):
            raise ValueError("LYARR_OLLAMA_TIMEOUT must be a positive number of seconds")
        data = Path(env.get("LYARR_DATA") or "~/.lyarr").expanduser().resolve()
        return cls(
            library=Path(env.get("LYARR_LIBRARY") or data / "books").expanduser().resolve(),
            output=Path(env.get("LYARR_OUTPUT") or data / "audiobooks").expanduser().resolve(),
            data=data,
            ollama_url=(env.get("LYARR_OLLAMA_URL") or "").rstrip("/"),
            ollama_model=env.get("LYARR_OLLAMA_MODEL") or "qwen3:8b",
            abs_url=(env.get("LYARR_ABS_URL") or "").rstrip("/"),
            abs_token=env.get("LYARR_ABS_TOKEN") or "",
            abs_library_id=env.get("LYARR_ABS_LIBRARY_ID") or "",
            ollama_timeout=ollama_timeout,
        )

    @property
    def voices_dir(self) -> Path:
        return self.data / "voices"
