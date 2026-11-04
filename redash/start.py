"""Start a local Redash dashboard using the distributed weekly Parquet."""
from contextlib import closing
import html
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import urlopen

import duckdb

HERE = Path(__file__).resolve().parent
LOCAL = HERE/'local'
MART = HERE.parent/'reports/alternative_weekly.parquet'
HOST = 'http://127.0.0.1:5087'


def export_mart():
    directory = LOCAL/'mart'
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as tmp, duckdb.connect() as source:
        rows = source.execute('SELECT week::VARCHAR AS week,* EXCLUDE(week) FROM read_parquet(?)', [str(MART)])
        fields = [x[0] for x in rows.description]
        file = Path(tmp)/'weekly.sqlite'
        with closing(sqlite3.connect(file)) as db, db:
            db.execute('CREATE TABLE alternative_weekly_coverage (' + ','.join(
                name + (' TEXT' if name in ('week','category_id') else ' INTEGER NOT NULL') for name in fields)+')')
            while batch := rows.fetchmany(8192):
                db.executemany('INSERT INTO alternative_weekly_coverage VALUES ('+','.join('?' for _ in fields)+')',batch)
            db.execute('CREATE UNIQUE INDEX slices ON alternative_weekly_coverage(max_age_days,ifnull(category_id,\'UNKNOWN\'),week)')
        file.replace(directory/file.name)


def compose(*args, capture=False):
    result = subprocess.run(['docker','compose','-f',str(HERE/'compose.yaml'),*args],
                            stdout=subprocess.PIPE if capture else None,text=True,check=True)
    return result.stdout.strip() if capture else None


def main():
    export_mart()
    env_file = HERE/'.env'
    if not env_file.exists():
        with open(env_file,'x',opener=lambda path,flags:os.open(path,flags,0o600)) as fp:
            for key in ('REDASH_SECRET_KEY','REDASH_COOKIE_SECRET','POSTGRES_PASSWORD','MP_DEMO_PASSWORD'):
                fp.write(f'{key}={secrets.token_hex(24)}\n')
    compose('up','-d','--wait','postgres','redis')
    ready = compose('exec','-T','postgres','psql','-U','redash','-d','redash','-tAc',
                    "SELECT to_regclass('public.organizations') IS NOT NULL",capture=True)
    if ready!='t':
        compose('run','--rm','server','create_db')
    compose('up','-d','server','worker')
    deadline = monotonic()+120
    while True:
        try:
            with urlopen(HOST+'/ping',timeout=3) as response:
                if response.status==200:
                    break
        except (OSError,URLError):
            pass
        if monotonic()>deadline:
            raise RuntimeError('Local Redash did not start within 120 seconds')
        sleep(1)
    result = compose('exec','-T','server','python','-c',
                     "exec(compile(open('/opt/marketpulse/setup.py').read(),'/opt/marketpulse/setup.py','exec'))",capture=True)
    configuration = json.loads(result.splitlines()[-1])
    with duckdb.connect() as db:
        for sample in configuration['checks']:
            expected = db.execute("""SELECT week::VARCHAR,sum(entries),sum(with_one),sum(with_three),
                       round(100.0*sum(with_one)/sum(entries),2), round(100.0*sum(with_three)/sum(entries),2)
                FROM read_parquet(?) WHERE max_age_days=? AND (?='ALL' OR coalesce(category_id,'UNKNOWN')=?)
                GROUP BY week ORDER BY week""",
                [str(MART),sample['age'],sample['category'],sample['category']]).fetchall()
            fields = ['Неделя','Входы','С одной и более','С тремя и более','Одна и более, %','Три и более, %']
            actual = [tuple(row[f] for f in fields) for row in sample['rows']]
            n,one,three = (sum(row[i] for row in expected) for i in (1,2,3))
            summary = sample['total']
            totals = (summary['Входы'],summary['С одной и более'],summary['С тремя и более'],summary['Охват, %'])
            if not expected or actual!=expected or totals!=(n,one,three,round(100*three/n,2)):
                raise ValueError(f"Redash result differs from Parquet: {sample['category']}, {sample['age']} days")
    url = HOST+configuration['path']
    (LOCAL/'open.html').write_text('<!doctype html><meta charset="utf-8"><title>MarketPulse · Redash</title>'
        '<meta http-equiv="refresh" content="0;url='+html.escape(url,quote=True)+'"><a href="'+url+'">Открыть дашборд</a>')
    print(f"Verified {len(configuration['checks'])} Redash slices against Parquet.\nOpen {LOCAL/'open.html'}")


if __name__=='__main__':
    main()
