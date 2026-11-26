from pathlib import Path

import pandas as pd
from entsoe import EntsoePandasClient
from entsoe.exceptions import NoMatchingDataError
from sqlalchemy import text

import config
from db import get_engine

DEFAULT_START = pd.Timestamp("2026-11-01", tz="UTC")  
RAW_ROOT = config.ROOT / "data" / "raw"



def query_load(client, start, end) -> pd.DataFrame:
    return client.query_load(config.COUNTRY_CODE, start=start, end=end)


def query_day_ahead_prices(client, start, end) -> pd.DataFrame:
    s = client.query_day_ahead_prices(config.COUNTRY_CODE, start=start, end=end)
    return s.to_frame(name=s.name or "price")


def now_hour() -> pd.Timestamp:
    """Pentru date masurate: pana la ora curenta."""
    return pd.Timestamp.now(tz="UTC").floor("h")


def end_of_tomorrow() -> pd.Timestamp:
    """Pentru preturi: pana la sfarsitul zilei de maine (ora Romaniei)."""
    midnight = pd.Timestamp.now(tz="Europe/Bucharest").normalize()
    return (midnight + pd.Timedelta(days=2)).tz_convert("UTC")


SOURCES = {
    "entsoe_load": {"query": query_load, "end": now_hour},
    "entsoe_day_ahead_prices": {"query": query_day_ahead_prices, "end": end_of_tomorrow},
}



def ensure_watermark_table(conn) -> None:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS bronze.ingestion_watermark (
            source text NOT NULL,
            country_code text NOT NULL,
            last_ts timestamptz NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (source, country_code)
        )
    """))


def get_watermark(conn, source: str) -> pd.Timestamp | None:
    ensure_watermark_table(conn)
    value = conn.execute(
        text("SELECT last_ts FROM bronze.ingestion_watermark "
             "WHERE source = :s AND country_code = :cc"),
        {"s": source, "cc": config.COUNTRY_CODE},
    ).scalar()
    return pd.Timestamp(value).tz_convert("UTC") if value else None


def set_watermark(conn, source: str, last_ts: pd.Timestamp) -> None:
    conn.execute(
        text("""
            INSERT INTO bronze.ingestion_watermark (source, country_code, last_ts)
            VALUES (:s, :cc, :ts)
            ON CONFLICT (source, country_code)
            DO UPDATE SET last_ts = EXCLUDED.last_ts, updated_at = now()
        """),
        {"s": source, "cc": config.COUNTRY_CODE, "ts": last_ts},
    )


def fetch(source: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    client = EntsoePandasClient(api_key=config.ENTSOE_API_KEY)
    df = SOURCES[source]["query"](client, start, end)

    df.index = df.index.tz_convert("UTC")
    df = df.rename_axis("ts").reset_index()
    df["country_code"] = config.COUNTRY_CODE
    return df


def fetch_to_parquet(source: str, start: pd.Timestamp, end: pd.Timestamp) -> Path:
    df = fetch(source, start, end)
    raw_dir = RAW_ROOT / source
    raw_dir.mkdir(parents=True, exist_ok=True)
    path = raw_dir / f"{config.COUNTRY_CODE}_{start:%Y%m%dT%H%M}_{end:%Y%m%dT%H%M}.parquet"
    df.to_parquet(path, index=False)
    print(f"[{source}] Salvat {path} ({len(df)} randuri)")
    return path



def load_parquet_to_db(source: str, path: Path) -> None:
    df = pd.read_parquet(path)

    with get_engine().begin() as conn:
        watermark = get_watermark(conn, source)
        if watermark is not None:
            df = df[df["ts"] > watermark]

        if df.empty:
            print(f"[{source}] Nimic nou de adaugat.")
            return

        df = df.assign(ingested_at=pd.Timestamp.now(tz="UTC"))
        df.to_sql(source, conn, schema="bronze", if_exists="append", index=False)
        set_watermark(conn, source, df["ts"].max())

    print(f"[{source}] Adaugate {len(df)} randuri in bronze{source}; watermark = {df['ts'].max()}")



def run(source: str) -> None:
    with get_engine().begin() as conn:
        watermark = get_watermark(conn, source)

    start = watermark or DEFAULT_START
    end = SOURCES[source]["end"]()

    if start >= end:
        print(f"[{source}] Date deja la zi (watermark = {watermark}).")
        return

    print(f"[{source}] Descarc de la {start} pana la {end}")
    try:
        path = fetch_to_parquet(source, start, end)
    except NoMatchingDataError:
        print(f"[{source}] ENTSO-E nu are inca date noi pentru interval")
        return

    load_parquet_to_db(source, path)


def main():
    if not config.ENTSOE_API_KEY:
        print("ENTSOE_API_KEY lipseste din .env ")
        return

    for source in SOURCES:
        run(source)


if __name__ == "__main__":
    main()
