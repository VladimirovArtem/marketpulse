"""Point-in-time supply of alternatives for first views of unavailable items."""
from pathlib import Path
from tempfile import TemporaryDirectory

from .pipeline import ROOT
from .report import number

SQL = ROOT / 'sql/investigations/alternative_coverage.sql'


def rate(n, d):
    return f'{100*n/d:.2f}%'.replace('.', ',') if d else '—'


def run(con, reports=ROOT / 'reports', provenance='Retailrocket 2015'):
    reports = Path(reports)
    reports.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=reports) as tmp:
        tmp = Path(tmp)
        con.execute('BEGIN')
        try:
            con.execute(SQL.read_text())
            rows = con.execute("""
                SELECT max_age_days,sum(entries),sum(known_category),sum(with_one),sum(with_three),
                       sum(mature_entries),sum(mature_with_one),sum(mature_with_three)
                FROM alternative_weekly_coverage GROUP BY 1 ORDER BY 1
            """).fetchall()
            expected = con.execute("""SELECT count(*) FROM visitors
                WHERE first_event='view' AND first_available=0""").fetchone()[0]
            if any(r[1] != expected or not 0 <= r[4] <= r[3] <= r[2] <= r[1] for r in rows):
                raise ValueError('Coverage counts do not reconcile with the first-entry cohort')
            con.execute("""COPY (SELECT * FROM alternative_weekly_coverage
                ORDER BY week, category_id NULLS LAST, max_age_days)
                TO ? (FORMAT PARQUET)""", [str(tmp/'alternative_weekly.parquet')])
            lines = ['# Охват доступными альтернативами', '', f'**Источник:** {provenance}.', '',
                     'Первый наблюдаемый вход посетителя в наборе начинается с просмотра недоступного товара. '
                     'Для каждого входа проверяем, сколько других товаров той же категории имели последний известный статус «доступен» в эту миллисекунду UTC.',
                     '', '| Давность статуса замены | Посетители | ≥1 товар | Доля | ≥3 товара | Доля |',
                     '|---|---:|---:|---:|---:|---:|']
            for days, n, known, one, three, *_ in rows:
                label = f'≤{days} сут.' if days else 'Без ограничения'
                lines.append(f'| {label} | {number(n)} | {number(one)} | {rate(one,n)} | {number(three)} | {rate(three,n)} |')
            if rows:
                _, n, known, _, _, mature, one, three = rows[0]
                week = next(r for r in rows if r[0]==7)
                lines += ['', f'У {number(n-known)} посетителей ({rate(n-known,n)}) категория исходного товара неизвестна. '
                          'Они входят в знаменатель. В витрине количество альтернатив для них равно NULL. '
                          'Для известной категории без подходящих товаров записан ноль.',
                          '', f'В сопоставимой с исходным экспериментальным планом когорте с полными семью сутками наблюдения '
                          f'{number(mature)} посетителей. Без ограничения давности хотя бы одна замена подтверждается для '
                          f'{number(one)} ({rate(one,mature)}), три для {number(three)} ({rate(three,mature)}). '
                          f'При пределе в семь суток доля с тремя заменами составляет {rate(week[7],mature)}.']
            cadence = con.execute('''
                WITH updates AS (SELECT DISTINCT property_ms FROM property_history WHERE property='available'),
                gaps AS (SELECT property_ms-lag(property_ms) OVER (ORDER BY property_ms) AS gap FROM updates)
                SELECT count(*),min(gap)/86400000.0,max(gap)/86400000.0 FROM gaps
            ''').fetchone()
            if cadence[1] is not None:
                lines += ['', f'Записи о наличии датированы {cadence[0]} разными моментами. Интервалы между '
                          f'ними составляют {cadence[1]:g}–{cadence[2]:g} суток. Поэтому ограничение в одни сутки '
                          'измеряет главным образом свежесть подтверждения в журнале. У товара без новой записи запас мог сохраниться.']
            lines += ['', '## Как читать результат', '',
                      'Метрика измеряет возможность собрать блок по журналу каталога. Общая категория ещё не гарантирует сходство, '
                      'ценовую сопоставимость или фактическое наличие на складе. Для прототипа стоит отдельно оценить качество подбора '
                      'и проверить свежесть складского статуса в момент показа.',
                      '', 'Один visitor ID учитывается один раз для каждой политики давности. Категория и доступность берутся '
                      'из независимых историй с временем не позже входа. Уход из категории, новое значение статуса или конфликт '
                      'отменяют предыдущее состояние. Ограничение в 1, 7 или 30 суток относится к возрасту записи о наличии кандидата '
                      'и включает точную границу. При неизвестной категории совпадение не засчитывается. '
                      'Товар входа недоступен и поэтому исключён из множества доступных кандидатов.',
                      '', '## Категории и недели', '',
                      'Полная агрегированная витрина входит в архив. Неделя начинается в понедельник UTC. '
                      'Доли для объединённых срезов рассчитываются делением сумм числителей на сумму знаменателей. '
                      '[Скачать Parquet](alternative_weekly.parquet) · [SQL построения](../sql/investigations/alternative_coverage.sql)',
                      '', '```sql', 'SELECT week, category_id, entries, with_one, with_three,',
                      '       round(100.0 * with_three / entries, 2) AS pct_three',
                      "FROM read_parquet('reports/alternative_weekly.parquet')",
                      'WHERE max_age_days = 7 ORDER BY entries DESC LIMIT 20;', '```', '',
                      'После сборки базы выполнить `python run.py coverage`. В DuckDB доступны '
                      '`alternative_entry_coverage` (посетитель × политика) и `alternative_weekly_coverage` '
                      '(неделя × категория × политика). ' +
                      ('Исходные свойства происходят из [Retailrocket](https://www.kaggle.com/datasets/retailrocket/ecommerce-dataset).'
                       if provenance=='Retailrocket 2015' else 'Свойства этого прогона синтетические; происхождение указано в начале отчёта.')]
            (tmp/'alternative_coverage.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')
            con.execute('COMMIT')
        except Exception:
            con.execute('ROLLBACK')
            raise
        for path in tmp.iterdir():
            path.replace(reports/path.name)
    print(f'Coverage saved to {reports}', flush=True)
