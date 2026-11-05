"""One exploratory ad hoc case selected by an explicit rule, with exact accounting."""
from datetime import timedelta
from pathlib import Path

from .pipeline import ROOT, records, write_json

SQL = ROOT/'sql/investigations/conversion_change.sql'


def decompose(con, before, after):
    cursor = con.execute(SQL.read_text(),[before,after])
    rows = [dict(zip([d[0] for d in cursor.description],r)) for r in cursor.fetchall()]
    n0, n1 = sum(r['n0'] for r in rows),sum(r['n1'] for r in rows)
    if not n0 or not n1:
        raise ValueError('Both comparison periods must be nonempty')
    rate0, rate1 = sum(r['b0'] for r in rows)/n0, sum(r['b1'] for r in rows)/n1
    components = {key:sum(r[key] for r in rows) for key in ('composition','within_stratum','entry_exit')}
    delta = rate1-rate0
    if abs(sum(components.values())-delta)>1e-12:
        raise ValueError('Decomposition does not reconcile with aggregate conversion')
    return dict(before=str(before),after=str(after),before_n=n0,after_n=n1,
                before_rate=rate0,after_rate=rate1,change=delta,components=components,
                common_support_before=sum(r['n0'] for r in rows if r['n0'] and r['n1'])/n0,
                common_support_after=sum(r['n1'] for r in rows if r['n0'] and r['n1'])/n1,
                strata=rows)


def run(con,directory=ROOT/'reports',min_week_visitors=100,provenance='Retailrocket 2015'):
    con.execute("""
        CREATE OR REPLACE TEMP TABLE change_weekly AS
        SELECT date_trunc('week',first_seen)::DATE AS week,
          coalesce(first_category,'unknown') category,coalesce(first_available,-1) availability,
          count(*) visitors,count_if(bought_7d) buyers
        FROM visitors
        WHERE first_event='view' AND complete_7d
          AND date_trunc('week',first_seen)>=(SELECT min(event_at) FROM events)
          AND date_trunc('week',first_seen)+INTERVAL '14 days'<=(SELECT max(event_at) FROM events)
        GROUP BY ALL
    """)
    weeks = records(con,'SELECT week,sum(visitors) visitors,sum(buyers) buyers FROM change_weekly GROUP BY week ORDER BY week')
    candidates = [(a,b) for a,b in zip(weeks,weeks[1:])
                  if b['week']-a['week']==timedelta(days=7) and min(a['visitors'],b['visitors'])>=min_week_visitors]
    if not candidates:
        raise ValueError('Need two adjacent fully observed weeks with enough first-view visitors')
    a,b = max(candidates,key=lambda ab:abs(ab[1]['buyers']/ab[1]['visitors']-ab[0]['buyers']/ab[0]['visitors']))
    result = decompose(con,a['week'],b['week'])
    quality = []
    for week in (a['week'],b['week']):
        cursor=con.execute("""SELECT
            (SELECT count(*) FROM raw_events WHERE epoch_ms(timestamp)>=?::DATE AND epoch_ms(timestamp)<?::DATE+INTERVAL '7 days') raw_events,
            (SELECT count(*) FROM events WHERE event_at>=?::DATE AND event_at<?::DATE+INTERVAL '7 days') clean_events,
            (SELECT sum(visitors) FILTER(WHERE availability=-1)::DOUBLE/sum(visitors) FROM change_weekly WHERE week=?) unknown_availability_share,
            (SELECT sum(visitors) FILTER(WHERE category='unknown')::DOUBLE/sum(visitors) FROM change_weekly WHERE week=?) unknown_category_share
        """,[week]*6)
        q=dict(zip([d[0] for d in cursor.description],cursor.fetchone()))
        q.update(week=week,exact_duplicates=q['raw_events']-q['clean_events'])
        q['unknown_availability_share']=q['unknown_availability_share'] or 0.
        q['unknown_category_share']=q['unknown_category_share'] or 0.
        quality.append(q)
    future=con.execute('SELECT count(*) FROM enriched_events WHERE availability_observed_ms>ts_ms OR category_observed_ms>ts_ms').fetchone()[0]
    if future:
        raise ValueError('Future catalog joins invalidate the investigation')
    result.update(provenance=provenance,selection='Largest absolute change between adjacent complete UTC weeks; exploratory',
                  candidate_pairs=len(candidates),min_week_visitors=min_week_visitors,weeks=weeks,
                  quality=quality,future_property_joins=future)
    directory=Path(directory)
    write_json(directory/'conversion_change.json',result)
    lines=['# Почему изменилась конверсия?', '',f'**Источник:** {provenance}.', '',
           f"Сравниваем недели {a['week']} и {b['week']}. Из {len(candidates)} пар соседних полных недель "
           'выбрана наибольшая абсолютная разница конверсии. Это разведочный выбор по уже просмотренным '
           'данным; p-value и подтверждение гипотезы на отложенной выборке не заявляются.', '',
           'Метрика: любой заказ за семь суток после первого наблюдаемого просмотра. '
           'Каждый посетитель входит в одну когорту. Полностью наблюдаются и календарная неделя, '
           'и исходы всех её участников. Первая наблюдаемая активность не означает регистрацию.', '',
           f"Конверсия изменилась с **{100*result['before_rate']:.3f}% до {100*result['after_rate']:.3f}%** "
           f"({100*result['change']:+.3f} п.п.). Размеры когорт: {result['before_n']:,} и {result['after_n']:,}.", '',
           '| Компонент | Вклад, п.п. |', '|---|---:|']
    labels={'composition':'Изменение состава по категории × наличию',
            'within_stratum':'Изменение конверсии внутри общих сегментов',
            'entry_exit':'Сегменты, присутствующие только в одном периоде'}
    for k,v in result['components'].items():
        lines.append(f'| {labels[k]} | {100*v:+.4f} |')
    lines += [f"| **Сумма** | **{100*sum(result['components'].values()):+.4f}** |", '',
              'Симметричная декомпозиция использует средние веса и конверсии двух периодов. '
              'Веса считаются по всей аудитории. Для отсутствующих сегментов не подставляется '
              'нулевая конверсия: их вклад выделен отдельно. Сумма сверяется с исходной разницей.', '',
              f"Общие сегменты покрывают {100*result['common_support_before']:.2f}% первой "
              f"и {100*result['common_support_after']:.2f}% второй аудитории.", '',
              '| Категория | Наличие (-1 неизвестно) | До, n | После, n | Общий вклад, п.п. |',
              '|---|---:|---:|---:|---:|']
    for r in result['strata'][:10]:
        lines.append(f"| {r['category']} | {r['availability']} | {r['n0']} | {r['n1']} | {100*r['total_contribution']:+.4f} |")
    lines += ['', '**Проверка данных.** Присоединений свойств из будущего: 0. Точные дубли событий '
              'по календарным неделям и доли неизвестных свойств у когорт:', '',
              '| Неделя | Сырые события | Удалены дубли | Неизвестно наличие | Неизвестна категория |',
              '|---|---:|---:|---:|---:|']
    for q in quality:
        lines.append(f"| {q['week']} | {q['raw_events']:,} | {q['exact_duplicates']} | "
                     f"{100*q['unknown_availability_share']:.2f}% | {100*q['unknown_category_share']:.2f}% |")
    dominant=max(result['components'],key=lambda k:abs(result['components'][k]))
    actions={
        'composition':'Сначала разобрать изменение входного трафика и ассортимента в сегментах с наибольшим вкладом. '
                      'Сам по себе сдвиг общего показателя не означает ухудшение карточки.',
        'within_stratum':'Сначала проверить события и пользовательские пути внутри сегментов с наибольшим вкладом, '
                         'затем сопоставить изменения ассортимента и продукта. Наблюдаемое движение ещё не указывает причину.',
        'entry_exit':'Сначала проверить, почему категории появились или исчезли из наблюдаемой аудитории, '
                     'включая полноту свойств и изменение ассортимента.'}
    lines += ['', '**Рекомендация команде.** '+actions[dominant], '',
              'Полноту логирования нельзя доказать этим датасетом: независимого журнала заказов и '
              'источников трафика нет. Изменение неизвестных статусов может отражать как каталог, '
              'так и сбор данных. Арифметический вклад не является причинным эффектом.', '',
              '[Полная декомпозиция и недельный ряд](conversion_change.json) · '
              '[SQL](../sql/investigations/conversion_change.sql)', '']
    (directory/'conversion_change.md').write_text('\n'.join(lines),encoding='utf-8')
    print(f'Conversion change: {a["week"]} → {b["week"]}: {100*result["change"]:+.3f} pp',flush=True)
    return result
