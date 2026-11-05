"""Plan a fixed-horizon, user-level test for an offerable block, with explicit scenario economics."""
from dataclasses import asdict, dataclass
from math import ceil, floor, isfinite

from .pipeline import ROOT, write_json
from .report import number
from .statistics import sample_size, wilson


@dataclass(frozen=True)
class Economics:
    cost: float = 360_000         # incremental build + operations for the rollout horizon, RUB
    buyer_margin: float = 1_200   # incremental contribution per additional unique buyer, RUB
    horizon_days: int = 365
    test_days: int = 90           # includes seven days of follow-up


def cohorts(con):
    rows = con.execute((ROOT/'sql/investigations/eligible_cohorts.sql').read_text()).fetchall()
    result = {}
    for label, start, end, mature_end, entrants, n, buyers in rows:
        mature_days = (mature_end-start).days+1
        all_days = (end-start).days+1
        result[label] = dict(visitors=n,buyers=buyers,conversion=buyers/n if n else None,ci95=wilson(buyers,n),
                             daily_eligible_visitors=n/mature_days,all_entries=entrants,full_daily=entrants/all_days,
                             first_day=start.isoformat(),last_mature_day=mature_end.isoformat(),last_day=end.isoformat(),
                             days=mature_days,all_days=all_days)
    return result


def duration(p0, relative_lift, traffic):
    n = sample_size(p0, relative_lift, alpha=.05, power=.8)
    days = ceil(2*n/traffic)
    return dict(relative_lift=relative_lift,extra_per_10000=p0*relative_lift*10000,n_per_group=n,
                enrollment_days=days,total_days=days+7)


def detectable_lift(p0, n):
    """Invert the same sample-size equation, holding a fixed number per group."""
    lo, hi = 0., (1.-1e-10)/p0-1
    if hi<=0 or sample_size(p0,hi)>n:
        return None
    for _ in range(52):
        mid = (lo+hi)/2
        if sample_size(p0,mid)>n:
            lo = mid
        else:
            hi = mid
    return hi


def evaluate(metrics, inputs=Economics()):
    if not all(isfinite(v) and v>0 for v in asdict(inputs).values()) or inputs.test_days<=7:
        raise ValueError('Costs, margin and horizon must be positive; test requires over seven days')
    group = metrics['three_fresh']
    p0, traffic = group['conversion'], group['daily_eligible_visitors']
    if not p0 or not 0 < p0 < 1 or traffic<=0:
        raise ValueError('Eligible cohort needs positive traffic, purchases and non-buyers')
    volume = traffic*inputs.horizon_days
    # After full rollout all eligible traffic can benefit. Only half sees treatment during the test.
    delta = inputs.cost/(volume*inputs.buyer_margin)
    base = duration(p0,.10,traffic)
    breakeven = duration(p0,delta/p0,traffic) if delta<1-p0 else None
    per_arm = floor(traffic*(inputs.test_days-7)/2)
    return dict(cohorts=metrics,assumptions=asdict(inputs),alpha=.05,power=.8,allocation='50/50',followup_days=7,
                eligible_rollout=volume,incremental_buyers_to_break_even=inputs.cost/inputs.buyer_margin,
                absolute_break_even=delta,relative_break_even=delta/p0,ten_percent=base,break_even=breakeven,
                ten_percent_margin=volume*p0*.1*inputs.buyer_margin,deadline_n_per_arm=per_arm,
                deadline_lift=detectable_lift(p0,per_arm))


def decimal(x,digits=2):
    return f'{x:.{digits}f}'.replace('.',',')


def pct(x,digits=2):
    return decimal(100*x,digits)+'%'


def run(con, inputs=Economics()):
    res = evaluate(cohorts(con),inputs)
    groups = res['cohorts']
    g, broad, one = [groups[key] for key in ('three_fresh','all_unavailable','one_fresh')]
    base, be = res['ten_percent'],res['break_even']
    traffic = g['daily_eligible_visitors']
    lines = ['# Стоит ли проверять блок замен на недоступной карточке?', '',
             '**Решение.** Сначала провести короткий пилот качества подбора и сбора событий. '
             'Запуск теста на покупки отложить до сверки современного потока, маржи и стоимости разработки.',
             '', '**Кто мог увидеть блок.** Первый наблюдаемый просмотр — недоступный товар. В ту же миллисекунду '
             'известны как минимум три других товара той же категории с подтверждением наличия за последние семь суток. '
             'Пригодность проверяется до назначения. Для расчёта базовой конверсии нужны полные семь суток после входа.',
             '', '| Аудитория | Посетители | Купили за 7 суток | Конверсия | В день |',
             '|---|---:|---:|---:|---:|']
    for label, a in [('Все входы через недоступную карточку',broad),('Есть ≥1 свежая замена',one),
                     ('**Есть ≥3 свежие замены**',g),('Есть ≥3, любая давность',groups['three_any_age'])]:
        lines.append(f"| {label} | {number(a['visitors'])} | {number(a['buyers'])} | {pct(a['conversion'],3) if a['conversion'] is not None else '—'} | {number(a['daily_eligible_visitors'])} |")
    lines += ['', f"95%-й интервал Уилсона для выбранной базы — {pct(g['ci95'][0],3)}–{pct(g['ci95'][1],3)}. "
              f"Поток рассчитан по {g['days']} календарным датам с {g['first_day']} по {g['last_mature_day']} UTC, "
              f"включая нулевые и неполные крайние дни. Если учесть и последние входы с незавершённым окном, "
              f"получается {number(g['all_entries'])} за {g['all_days']} дней, или {number(g['full_daily'])} в день.",
              '', '**Экономика сценария.** Затраты на разработку и поддержку за весь горизонт приняты равными '
              f"{number(inputs.cost)} ₽, вклад одного дополнительного покупателя после переменных расходов — "
              f"{number(inputs.buyer_margin)} ₽. При полном охвате за {inputs.horizon_days} дней это "
              f"{number(res['eligible_rollout'])} подходящих посетителей. Для окупаемости нужно "
              f"{number(ceil(res['incremental_buyers_to_break_even']))} дополнительных покупателей, "
              f"или {decimal(res['absolute_break_even']*10000)} на 10 000 входов "
              f"(+{pct(res['relative_break_even'])} к базе). При +10% вклад составил бы "
              f"{number(res['ten_percent_margin'])} ₽ до вычета затрат. Цены и горизонт — допущения учебного сценария.",
              '', '| Какой прирост проверяем | На 10 000 входов | На вариант | Набор | До решения |',
              '|---|---:|---:|---:|---:|']
    for label, plan in [('+10% к базе',base),(f"Окупаемость (+{pct(res['relative_break_even'])})",be)]:
        if plan:
            lines.append(f"| {label} | {decimal(plan['extra_per_10000'])} | {number(plan['n_per_group'])} | "
                         f"{plan['enrollment_days']} дн. | {plan['total_days']} дн. |")
        else:
            lines.append(f'| {label} | {decimal(res["absolute_break_even"]*10000)} | недостижимо при этой базе | — | — |')
    lines += ['', 'Фиксированный двусторонний тест двух долей, α = 5%, мощность 80%, группы 50/50. '
              'Мощность рассчитана для отличия от нуля. При решении о раскатке нужно также сопоставить нижнюю границу интервала прироста с порогом окупаемости. Событие успеха — любая покупка посетителя за семь суток. В знаменателе все назначенные. '
              f"Если до решения есть {inputs.test_days} дней, на набор остаётся {inputs.test_days-7}, "
              f"по {number(res['deadline_n_per_arm'])} участников на группу. "]
    detectable = res['deadline_lift']
    if detectable is not None:
        lines[-1] += f'Минимальный обнаружимый прирост при таком сроке — +{pct(detectable)}. '
    else:
        lines[-1] += 'Этого объёма недостаточно даже для предельного достижимого прироста. '
    if be and be['total_days']<=inputs.test_days:
        lines[-1] += 'При этих вводных обнаружение эффекта такого размера укладывается в выбранный срок.'
    else:
        lines[-1] += 'При этих вводных обнаружить эффект на уровне окупаемости с выбранной мощностью за этот срок не получается.'
    lines += ['', '**Условие перехода к A/B.** Пилот должен подтвердить свежесть склада, приемлемость замен по цене '
              'и характеристикам и полноту связи «назначение → событие → заказ». Затем подставить измеренный поток '
              'и экономику команды, согласовать допустимый срок и зафиксировать порог эффекта до запуска. '
              'Исторические данные Retailrocket 2015 года не измеряют эффект блока.',
              '', '[Исходная когорта и окно покупки](../sql/investigations/eligible_cohorts.sql) · '
              '[Числа и допущения](../reports/eligible_decision.json) · [Протокол теста](experiment_protocol.md)']
    write_json(ROOT/'reports/eligible_decision.json',res)
    (ROOT/'docs/product_decision.md').write_text('\n'.join(lines)+'\n')
    print(f"Eligible cohort {g['buyers']}/{g['visitors']}, +10% test {base['total_days']} days",flush=True)
    return res
