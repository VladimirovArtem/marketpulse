"""Prespecified descriptive robustness grid; no causal effects or segment search."""
from math import ceil
from pathlib import Path

from .decision import Economics
from .pipeline import ROOT, records, write_json
from .statistics import sample_size, wilson

DAY = 86_400_000


def unknown_bounds(known_zero, known_one, unknown):
    """Sharp extreme reassignment bounds for an associative difference of rates.

    Unknown buyers and nonbuyers may have arbitrary latent availability. This
    does not impute any individual's state or address confounding of known states.
    """
    n0, b0 = known_zero
    n1, b1 = known_one
    nu, bu = unknown
    if not n0 or not n1:
        return None
    lower = b1/(n1+nu-bu) - (b0+bu)/(n0+bu)
    upper = (b1+bu)/(n1+bu) - b0/(n0+nu-bu)
    return dict(lower=lower, upper=upper, known_difference=b1/n1-b0/n0,
                method='Extreme allocation of unknown buyers/nonbuyers; association, not causal')


def run(con, directory=ROOT/'reports', economics=Economics(), provenance='Retailrocket 2015'):
    directory = Path(directory)
    con.execute((ROOT/'sql/investigations/sensitivity.sql').read_text())
    start, end = con.execute('SELECT min(first_ms),(SELECT max(ts_ms) FROM events) FROM sensitivity_outcomes').fetchone()
    if start is None or end-start < 14*DAY:
        raise ValueError('Sensitivity analysis needs at least fourteen observed days')
    # Pass the observation cutoff separately; never derive it from eligible traffic.
    query = """
        WITH settings AS (
          SELECT * FROM (VALUES(1),(7),(14)) w(window_days)
          CROSS JOIN (VALUES(1),(3),(5)) k(min_alternatives)
          CROSS JOIN (VALUES(1),(3),(7)) a(age_days)
          CROSS JOIN (VALUES('common_14d'),('window_mature')) p(population)
        )
        SELECT s.*,count(e.visitor_id) visitors,
               count(e.visitor_id) FILTER (WHERE e.first_purchase_ms<e.first_ms+s.window_days::BIGINT*86400000) buyers
        FROM settings s LEFT JOIN sensitivity_entries e ON e.age_days=s.age_days
         AND e.alternatives>=s.min_alternatives
         AND e.first_ms<=?-(CASE WHEN s.population='common_14d' THEN 14 ELSE s.window_days END)::BIGINT*86400000
        GROUP BY ALL ORDER BY population,window_days,age_days,min_alternatives
    """
    cursor = con.execute(query, [end])
    grid = [dict(zip([d[0] for d in cursor.description], row)) for row in cursor.fetchall()]
    for row in grid:
        maturity = 14 if row['population']=='common_14d' else row['window_days']
        days = (end-maturity*DAY)//DAY-start//DAY+1
        n, b = row['visitors'], row['buyers']
        row.update(calendar_days=days, daily_eligible=n/days, conversion=b/n if n else None,
                   ci95=wilson(b,n), ten_percent_total_days=None, break_even_total_days=None,
                   relative_break_even=None, fits_deadline=False)
        if 0 < b < n:
            p, traffic = b/n, n/days
            row['ten_percent_total_days'] = (ceil(2*sample_size(p,.1)/traffic)+row['window_days']
                                               if p*1.1<1 else None)
            delta = economics.cost/(traffic*economics.horizon_days*economics.buyer_margin)
            row['relative_break_even'] = delta/p
            if p+delta<1:
                row['break_even_total_days'] = ceil(2*sample_size(p,delta/p)/traffic)+row['window_days']
                row['fits_deadline'] = row['break_even_total_days'] <= economics.test_days
    profile = records(con, f"""
        SELECT first_available available,count(*) visitors,
          count(*) FILTER(WHERE first_purchase_ms<first_ms+7::BIGINT*{DAY}) buyers
        FROM sensitivity_outcomes WHERE first_ms<={int(end)}-7::BIGINT*{DAY}
        GROUP BY ALL ORDER BY first_available NULLS LAST
    """)
    by_state = {r['available']:(r['visitors'],r['buyers']) for r in profile}
    unknown = unknown_bounds(by_state.get(0,(0,0)),by_state.get(1,(0,0)),by_state.get(None,(0,0)))
    baseline = next(r for r in grid if (r['population'],r['window_days'],r['age_days'],r['min_alternatives'])
                    == ('window_mature',7,7,3))
    result = dict(provenance=provenance, observation_start_ms=start, observation_end_ms=end,
                  grid=grid, availability_profile=profile, unknown_reassignment_bounds=unknown,
                  baseline=baseline, assumptions=vars(economics))
    write_json(directory/'sensitivity.json',result)
    lines = ['# Устойчивость рекомендации', '', f'**Источник:** {provenance}.', '',
             'Сетка определена до её вычисления: окно покупки 1/7/14 дней, свежесть наличия '
             '1/3/7 дней, минимум 1/3/5 замен. Это описательная проверка, не набор A/B-тестов. '
             'Подходящие товары определяются в момент входа; покупка — любая transaction после '
             'первого просмотра и строго до конца окна.', '',
             '**Сопоставление окон.** Ниже везде полные 14 суток наблюдения. Внутри одной '
             'политики замен пользователи одинаковы для всех трёх окон; между политиками '
             'меняется аудитория. В JSON дополнительно есть `window_mature`: максимальная '
             'наблюдаемая аудитория каждого окна. Различия двух таблиц не являются эффектом окна.', '',
             '| Окно | Свежесть | ≥ замен | Посетители | Купили | Конверсия | +10%, дней | Прирост для окупаемости | Его обнаружение, дней |',
             '|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in grid:
        if r['population'] != 'common_14d':
            continue
        conversion = f"{100*r['conversion']:.3f}%" if r['conversion'] is not None else '—'
        breakeven = f"+{100*r['relative_break_even']:.1f}%" if r['relative_break_even'] is not None else '—'
        lines.append(f"| {r['window_days']} | {r['age_days']} | {r['min_alternatives']} | {r['visitors']:,} | "
                     f"{r['buyers']:,} | {conversion} | {r['ten_percent_total_days'] or '—'} | {breakeven} | {r['break_even_total_days'] or '—'} |")
    common = [r for r in grid if r['population']=='common_14d']
    feasible = [r for r in common if r['fits_deadline']]
    lines += ['', f"При одинаковых учебных затратах {economics.cost:,.0f} ₽ и вкладе покупателя "
              f"{economics.buyer_margin:,.0f} ₽ обнаружение прироста на уровне окупаемости "
              f"укладывается в {economics.test_days} дней в {len(feasible)} из {len(common)} сценариев. "
              'Это не основание выбирать удобную метрику после просмотра результатов: окно '
              'должно соответствовать циклу покупки, а минимальный эффект — экономике. '
              'Строгое требование свежести уменьшает охват и повышает необходимый относительный '
              'прирост; короткий тест большого прироста не делает такую гипотезу более вероятной. '
              'Обнаружение отличия от нуля не доказывает превышение порога окупаемости. '
              'Вклад покупателя принят одинаковым при всех окнах; в реальном решении это требует проверки.', '',
              '**Неизвестное наличие.** Профиль относится к посетителям с полными семью сутками, '
              'а не ко всем событиям. Неизвестные значения не заменяются нулём.', '',
              '| Статус | Посетители | Купили |', '|---|---:|---:|']
    for r in profile:
        lines.append(f"| {r['available'] if r['available'] is not None else 'неизвестно'} | {r['visitors']:,} | {r['buyers']:,} |")
    if unknown:
        lines += ['', f"Если произвольно распределить неизвестных покупателей и непокупателей между "
                  f"статусами, разница «доступный − недоступный» лежит в пределах "
                  f"[{100*unknown['lower']:.3f}; {100*unknown['upper']:.3f}] п.п. "
                  'Это крайние границы при отсутствии ограничений на механизм пропусков, '
                  'не доверительный интервал и не причинный эффект. Они не учитывают ошибки известных статусов.']
    lines += ['', 'Поток рассчитан по общему календарю с нулевыми днями и частичными краями. '
              'Планирование использует двустороннюю нормальную аппроксимацию, α=5%, мощность 80%; '
              'срок включает соответствующее окно дозревания. Нулевая база не превращается '
              'в нулевую длительность: расчёт обозначен как недоступный.', '',
              '[Все 54 сценария, интервалы и параметры](sensitivity.json) · '
              '[SQL](../sql/investigations/sensitivity.sql)', '']
    (directory/'sensitivity.md').write_text('\n'.join(lines),encoding='utf-8')
    print(f'Sensitivity: {len(grid)} scenarios; baseline {baseline["buyers"]}/{baseline["visitors"]}',flush=True)
    return result
