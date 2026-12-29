from importlib.resources import files

import psycopg


def migrate(url: str) -> list[str]:
    """Applies the migrations that this database does not have yet."""
    applied = []
    with psycopg.connect(url) as connection:
        # Two copies that start together must not both run them.
        connection.execute("SELECT pg_advisory_xact_lock(7001)")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS migrations (name text PRIMARY KEY, at timestamptz NOT NULL DEFAULT now())"
        )
        done = {name for (name,) in connection.execute("SELECT name FROM migrations")}
        for file in sorted(files("assistant").joinpath("migrations").iterdir(), key=lambda f: f.name):
            if file.name.endswith(".sql") and file.name not in done:
                connection.execute(file.read_bytes())
                connection.execute("INSERT INTO migrations (name) VALUES (%s)", [file.name])
                applied.append(file.name)
    return applied
