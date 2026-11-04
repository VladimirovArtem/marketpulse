"""Compare both implementations on one read-only snapshot and disposable output tables."""
import json
from pathlib import Path
import platform
import re
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

import duckdb

from .coverage import SQL
from .pipeline import ROOT

TARGET = 'alternative_entry_coverage'
WEEKLY = 'alternative_weekly_coverage'
BEFORE = ROOT / 'sql/benchmarks/entry_before.sql'
DDL = re.compile(r'CREATE OR REPLACE (?:TEMP )?TABLE (\w+) AS\s+', re.I)


def stages(con):
    result = {}
    for statement in con.extract_statements(SQL.read_text()):
        match = DDL.search(statement.query)
        if not match:
            raise ValueError('Unexpected statement in coverage pipeline')
        result[match[1]] = (statement.query[match.start():match.end()], statement.query[match.end():])
    return result


def measure(con, query):
    start = perf_counter()
    con.execute(query)
    return (perf_counter() - start) * 1000


def differences(con, left, right):
    sql = f'SELECT count(*) FROM (SELECT * FROM {left} EXCEPT ALL SELECT * FROM {right})'
    return con.execute(sql).fetchone()[0]


def run(database, reports=ROOT / 'reports/sql_benchmark', repeats=8):
    reports = Path(reports)
    reports.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp, duckdb.connect(str(Path(tmp)/'bench.duckdb')) as con:
        source = str(Path(database).resolve()).replace("'", "''")
        con.execute(f"ATTACH '{source}' AS src (READ_ONLY)")
        con.execute("SET search_path='bench,src'")
        con.execute('SET threads=4')
        queries = stages(con)
        old = BEFORE.read_text()
        prefix, new = queries[TARGET]
        # Measure every original stage on an identical connection, with disk CTAS for the marts.
        stage_times = {key: [] for key in queries}
        for i in range(4):
            for name, (ddl, body) in queries.items():
                elapsed = measure(con, ddl + (old if name == TARGET else body))
                if i:
                    stage_times[name].append(elapsed)
        time_ms = {label: [] for label in ('before','after')}
        versions = {'before': old, 'after': new}
        for i in range(repeats + 2):
            order = ('before','after') if i%2==0 else ('after','before')
            for label in order:
                elapsed = measure(con, prefix + versions[label])
                if i >= 2:
                    time_ms[label].append(elapsed)
        checks = {}
        for label, body in versions.items():
            con.execute(prefix + body)
            con.execute(f'CREATE TABLE entries_{label} AS SELECT * FROM {TARGET}')
            con.execute(''.join(queries[WEEKLY]))
            con.execute(f'CREATE TABLE weekly_{label} AS SELECT * FROM {WEEKLY}')
            plan = con.execute('EXPLAIN ANALYZE ' + prefix + body).fetchone()[1]
            (reports/f'{label}.txt').write_text(plan.rstrip()+'\n')
        for table in ('entries','weekly'):
            a, b = f'{table}_before', f'{table}_after'
            checks[table] = dict(rows=con.execute(f'SELECT count(*) FROM {a}').fetchone()[0],
                                 before_minus_after=differences(con,a,b), after_minus_before=differences(con,b,a))
            if checks[table]['before_minus_after'] or checks[table]['after_minus_before']:
                raise ValueError(f'Full-row multiset mismatch in {table}: {checks[table]}')
        counts = {name: con.execute(f'SELECT count(*) FROM src.{name}').fetchone()[0]
                  for name in ('property_history','visitors','enriched_events')}
    data = dict(duckdb=duckdb.__version__,os=platform.system(),arch=platform.machine(),threads=4,
                inputs=counts,original_stage_ms=stage_times,paired_runs_ms=time_ms,checks=checks)
    (reports/'measurements.json').write_text(json.dumps(data,indent=2)+'\n')
    old_ms, new_ms = median(time_ms['before']),median(time_ms['after'])
    lines = ['# Оптимизация расчёта охвата', '',
             f'На полном Retailrocket медиана времени построения витрины входов изменилась с '
             f'**{old_ms:.1f} до {new_ms:.1f} мс** ({old_ms/new_ms:.2f}× на этой машине).',
             '', '## Замеры исходного конвейера', '',
             '| Этап | Медиана, мс |','|---|---:|']
    for name, values in stage_times.items():
        lines.append(f'| `{name}` | {median(values):.1f} |')
    slowest = max(stage_times, key=lambda k: median(stage_times[k]))
    lines += ['', f'Самый долгий этап в этом замере — `{slowest}`. В исходной версии построения '
              'витрины входов каждая строка посетителя размножалась по четырём политикам свежести перед ASOF JOIN. '
              'Теперь для каждого изменения категории в каталоге собираются четыре счётчика. '
              'При отсутствии обновления конкретной политики сохраняется её прежнее значение. '
              'SQL находит состояние категории один раз на вход, после чего возвращает прежнюю длинную форму витрины. '
              'Для одновременных первых просмотров используется наименьший ID товара, как в исходном запросе.',
              '', '| Результат | Строк | До минус после | После минус до |','|---|---:|---:|---:|']
    for table, row in checks.items():
        lines.append(f"| {table} | {row['rows']:,} | {row['before_minus_after']} | {row['after_minus_before']} |".replace(',', ' '))
    lines += ['', 'Сверка выполняет EXCEPT ALL по всем колонкам в обе стороны, включая NULL и повторы. '
              'Она охватывает посетительскую таблицу и последующую недельную агрегацию.',
              '', f'DuckDB {data["duckdb"]}, {data["os"]} {data["arch"]}, четыре потока. '
              'Обе версии читают одну базу в режиме read-only и одинаковые промежуточные таблицы. '
              'Замер wall-clock включает создание таблицы в отдельной временной файловой БД. '
              'Для поиска узкого места выполнены прогрев и три полных прохода исходного конвейера. '
              f'Для сравнения самого запроса — два прогревочных прохода каждой версии и по {repeats} замеров '
              'с чередованием порядка AB/BA. Планы сняты отдельными запусками. Холодный старт и отрисовка Redash в замер не входят.',
              '', '[SQL до](../../sql/benchmarks/entry_before.sql) · [SQL после, этап alternative_entry_coverage]'
              '(../../sql/investigations/alternative_coverage.sql) · [EXPLAIN ANALYZE до](before.txt) · '
              '[EXPLAIN ANALYZE после](after.txt) · [Все исходные замеры](measurements.json)',
              '', 'Воспроизведение из корня проекта после сборки базы — `python run.py benchmark`.']
    (reports/'README.md').write_text('\n'.join(lines)+'\n')
    print(lines[2], flush=True)
