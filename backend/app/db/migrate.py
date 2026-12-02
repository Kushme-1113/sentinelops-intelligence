from pathlib import Path

from app.core.db import get_db_conn
from app.core.logging import configure_logging, get_logger

logger = get_logger(__name__)
MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def run_migrations() -> list[str]:
    applied: list[str] = []
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            conn.commit()
            cur.execute("SELECT version FROM schema_migrations")
            existing = {r["version"] for r in cur.fetchall()}
            for path in files:
                if path.name in existing:
                    continue
                cur.execute(path.read_text(encoding="utf-8"))
                cur.execute(
                    "INSERT INTO schema_migrations (version) VALUES (%s) ON CONFLICT DO NOTHING",
                    (path.name,),
                )
                conn.commit()
                applied.append(path.name)
                logger.info("Applied migration %s", path.name)
    return applied


if __name__ == "__main__":
    configure_logging()
    print("Applied:", run_migrations())
