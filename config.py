import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_env() -> None:
    """Reads env.txt / .env. Real environment variables always win."""
    for name in ("env.txt", ".env"):
        path = BASE_DIR / name
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip().strip('"').strip("'")
            if value:
                os.environ.setdefault(key.strip(), value)


_load_env()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

ADMIN_IDS = {
    int(x)
    for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",")
    if x.isdigit()
}

DB_PATH = os.getenv("DB_PATH", str(BASE_DIR / "data" / "bot.db"))

Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
