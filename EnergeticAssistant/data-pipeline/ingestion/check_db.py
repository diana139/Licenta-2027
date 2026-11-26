from sqlalchemy import text

from db import get_engine

with get_engine().connect() as conn:
    db, version = conn.execute(text("select current_database(), version()")).one()
    print("Conectat la baza:", db)
    print("Versiune:", version.split(",")[0])

    schemas = conn.execute(text(
        "select schema_name from information_schema.schemata "
        "where schema_name not like 'pg_%' and schema_name <> 'information_schema' "
        "order by 1"
    )).scalars().all()
    print("Scheme:", schemas)
