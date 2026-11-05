from __future__ import annotations

import hashlib
import json
import platform
import time
import urllib.request
import zipfile
from pathlib import Path

import duckdb
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SOURCE = 'https://www.kaggle.com/api/v1/datasets/download/retailrocket/ecommerce-dataset'
FILES = ['events.csv', 'item_properties_part1.csv', 'item_properties_part2.csv', 'category_tree.csv']


def write_json(path: Path, value):
    def convert(x):
        if isinstance(x, np.generic): return x.item()
        if hasattr(x, 'isoformat'): return x.isoformat()
        raise TypeError(type(x).__name__)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=convert, allow_nan=False))


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''): h.update(chunk)
    return h.hexdigest()


def download(raw: Path):
    raw.mkdir(parents=True, exist_ok=True)
    if all((raw/f).exists() for f in FILES): return
    archive = raw/'retailrocket.zip'
    temporary = raw/'retailrocket.zip.part'
    if not archive.exists():
        print('Downloading public Retailrocket dataset (~291 MiB)…', flush=True)
        urllib.request.urlretrieve(SOURCE, temporary)
        temporary.replace(archive)
    with zipfile.ZipFile(archive) as z:
        # Explicit allowlist; no archive paths are trusted.
        for name in FILES:
            with z.open(name) as src, (raw/name).open('wb') as dst:
                import shutil
                shutil.copyfileobj(src, dst)


def records(con, query):
    result = con.execute(query)
    cols = [x[0] for x in result.description]
    return [dict(zip(cols,row)) for row in result.fetchall()]


def build(raw: Path, db: Path, reports: Path = ROOT/'reports'):
    db.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db))
    con.execute("SET TimeZone='UTC'; SET threads=4; SET memory_limit='3GB';")
    con.execute('CREATE OR REPLACE TABLE raw_events AS SELECT * FROM read_csv(?, header=true, '
                "columns={'timestamp':'BIGINT','visitorid':'BIGINT','event':'VARCHAR','itemid':'BIGINT','transactionid':'BIGINT'})",
                [str(raw/'events.csv')])
    invalid = con.execute("SELECT count(*) FROM raw_events WHERE timestamp IS NULL OR timestamp<0 "
                          "OR visitorid IS NULL OR itemid IS NULL OR event IS NULL "
                          "OR event NOT IN ('view','addtocart','transaction')").fetchone()[0]
    if invalid: raise ValueError(f'{invalid} invalid events: investigate before analysis')
    con.execute("CREATE OR REPLACE TABLE raw_properties AS SELECT * FROM read_csv(?, header=true, "
                "columns={'timestamp':'BIGINT','itemid':'BIGINT','property':'VARCHAR','value':'VARCHAR'}) "
                "WHERE property IN ('available','categoryid')",
                [[str(raw/'item_properties_part1.csv'),str(raw/'item_properties_part2.csv')]])
    for script in sorted((ROOT/'sql').glob('*.sql')):
        print(f'Running {script.name}', flush=True)
        con.execute(script.read_text())
    quality = records(con, """SELECT
      (SELECT count(*) FROM raw_events) AS raw_events,
      (SELECT count(*) FROM events) AS clean_events,
      (SELECT count(*) FROM visitors) AS visitors,
      (SELECT count(*) FROM sessions) AS sessions,
      (SELECT count(*) FROM events WHERE event='transaction' AND transaction_id IS NULL) AS purchase_missing_id,
      (SELECT count(*) FROM property_history WHERE value IS NULL) AS conflicting_property_snapshots,
      (SELECT count(*) FROM enriched_events WHERE availability_observed_ms>ts_ms OR category_observed_ms>ts_ms) AS future_property_joins,
      (SELECT count(*) FROM enriched_events WHERE available IS NULL) AS availability_unknown,
      (SELECT count(*) FROM enriched_events WHERE category_id IS NULL) AS category_unknown,
      (SELECT min(event_at) FROM events) AS start,
      (SELECT max(event_at) FROM events) AS end""")[0]
    assert quality['future_property_joins']==0
    quality['duplicates_removed'] = quality['raw_events']-quality['clean_events']
    quality['files'] = [{ 'name': f, 'bytes': (raw/f).stat().st_size, 'sha256': sha256(raw/f)} for f in FILES]
    quality['python'] = platform.python_version()
    quality['duckdb'] = duckdb.__version__
    write_json(Path(reports)/'data_quality.json',quality)
    con.execute('CHECKPOINT')
    return con, quality
