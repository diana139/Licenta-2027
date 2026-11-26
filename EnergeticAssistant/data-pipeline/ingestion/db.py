from sqlalchemy import create_engine
from sqlalchemy.engine import URL
import config


def get_engine():
    url = URL.create(
        "postgresql+psycopg",
        username=config.POSTGRES_USER,
        password=config.POSTGRES_PASSWORD,
        host=config.POSTGRES_HOST,
        port=config.POSTGRES_PORT,
        database=config.POSTGRES_DB,
    )
    return create_engine(url)
