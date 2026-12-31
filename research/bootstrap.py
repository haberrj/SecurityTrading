"""One-shot setup for the private Compose stack. Role secrets live on separate volumes."""

import os
import secrets
from pathlib import Path

import psycopg
from psycopg import sql

from .database import migrate
from .migration import import_sqlite
from .platformkit import environment

ROLES = ("dashboard", "ingestion", "analysis", "calculation", "operations")
ROOT = Path("/bootstrap")


def provision():
    if environment() != "development":
        raise RuntimeError(
            "Provision verified TLS connections externally for deployed environments"
        )

    def write(path, content):
        if not path.exists():
            with path.open("x") as f:
                f.write(content)
        return path.read_text().strip()

    write(ROOT / "admin" / "password", secrets.token_hex(32))
    key = write(ROOT / "redis" / "password", secrets.token_hex(32))
    write(
        ROOT / "redis" / "redis.conf",
        f"requirepass {key}\nappendonly yes\nmaxmemory-policy noeviction\n",
    )
    for role in ROLES:
        write(
            ROOT / role / "dsn",
            f"postgresql://st_{role}:{secrets.token_hex(32)}@db/research",
        )
    write(ROOT / "broker" / "url", f"redis://:{key}@redis:6379/0")


def grants(db, urls):
    from psycopg.conninfo import conninfo_to_dict

    for role in ROLES:
        login = "st_" + role
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (login,)).fetchone():
            if urls is None:
                raise RuntimeError(f"Provision the role {login} before granting access")
            db.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(login),
                    sql.Literal(conninfo_to_dict(urls[role])["password"]),
                )
            )
    db.execute("""
        REVOKE CREATE ON SCHEMA public FROM PUBLIC;
        GRANT USAGE ON SCHEMA public TO st_dashboard,st_ingestion,st_analysis,st_calculation,st_operations;
        GRANT SELECT ON research_schema,reports TO st_dashboard,st_ingestion,st_analysis,st_calculation,st_operations;
        GRANT SELECT ON valuations,preferences,batches,inputs TO st_dashboard,st_ingestion,st_analysis;
        GRANT SELECT ON observations,imports TO st_dashboard,st_ingestion;
        GRANT SELECT ON failures TO st_ingestion;
        GRANT SELECT ON jobs,job_history TO st_analysis,st_dashboard,st_ingestion,st_operations;
        GRANT SELECT ON quote_versions,quotes,events,sources,budgets TO st_dashboard,st_ingestion,st_operations;
        GRANT SELECT ON scenarios TO st_dashboard,st_calculation;
        GRANT INSERT,UPDATE,DELETE ON observations,failures,quotes,events,sources,budgets,batches,inputs TO st_ingestion;
        GRANT INSERT ON quote_versions TO st_ingestion;
        GRANT INSERT ON reports,valuations TO st_analysis;
        GRANT USAGE ON SEQUENCE reports_id_seq TO st_analysis;
        GRANT USAGE ON SEQUENCE batches_id_seq,observations_id_seq TO st_ingestion;
        GRANT INSERT,UPDATE,DELETE ON job_history TO st_analysis,st_ingestion,st_operations;
        GRANT INSERT,UPDATE ON jobs TO st_analysis,st_ingestion,st_operations;
        REVOKE INSERT,UPDATE ON scenarios FROM st_dashboard;
        GRANT INSERT(key,report,settings,created,expires) ON scenarios TO st_dashboard;
        GRANT UPDATE,DELETE ON scenarios TO st_calculation;
        REVOKE SELECT ON scenarios FROM st_ingestion,st_operations,st_analysis;
    """)


def main():
    if os.environ.get("PROVISION") == "1":
        provision()
        return
    if environment() != "development":
        raise RuntimeError("Use operator migration on the verified deployment database")
    with psycopg.connect(
        host="db",
        dbname="research",
        user="postgres",
        password=(ROOT / "admin" / "password").read_text(),
    ) as db:
        migrate(db)
        grants(db, {role: (ROOT / role / "dsn").read_text() for role in ROLES})
        path = Path(os.getenv("RESEARCH_DB", "data/research.sqlite3"))
        if path.is_file() and not db.execute("SELECT 1 FROM imports").fetchone():
            print("Verified legacy import", import_sqlite(db, path))


if __name__ == "__main__":
    main()
