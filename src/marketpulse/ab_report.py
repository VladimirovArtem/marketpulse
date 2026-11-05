"""Fixed-horizon user-level experiment analysis, with gates before inference.

All timestamps are integer UTC milliseconds. This module never treats an
exposure or a click as the denominator. See docs/ab_analysis.md for the contract.
"""
from collections import Counter
from dataclasses import asdict, dataclass
import math
from pathlib import Path
import sqlite3

import numpy as np
from scipy.stats import binomtest, fisher_exact, norm

from .pipeline import ROOT, write_json
from .statistics import wilson

DAY = 86_400_000
ARMS = ('control', 'treatment')


@dataclass(frozen=True)
class Plan:
    experiment_id: str
    enrollment_start_ms: int
    enrollment_end_ms: int  # exclusive
    as_of_ms: int
    data_complete_through_ms: int  # conservative event-time watermark
    followup_days: int = 7
    treatment_share: float = .5
    alpha: float = .05
    srm_alpha: float = .001
    minimum_effect: float = .005  # absolute probability, chosen before launch

    def validate(self):
        if not isinstance(self.experiment_id,str) or not self.experiment_id.strip():
            raise ValueError('Experiment ID must be a nonempty string')
        timestamps = (self.enrollment_start_ms, self.enrollment_end_ms,
                      self.as_of_ms, self.data_complete_through_ms)
        if any(type(t) is not int or t < 0 for t in timestamps):
            raise ValueError('Timestamps must be nonnegative integer UTC milliseconds')
        if self.enrollment_start_ms >= self.enrollment_end_ms:
            raise ValueError('Enrollment interval must be nonempty')
        if self.data_complete_through_ms > self.as_of_ms:
            raise ValueError('The data watermark cannot be in the future')
        if type(self.followup_days) is not int or self.followup_days <= 0:
            raise ValueError('Follow-up must be a positive integer number of days')
        if not all(0 < x < 1 for x in (self.alpha, self.srm_alpha, self.treatment_share)):
            raise ValueError('Probabilities must lie strictly between zero and one')
        if not math.isfinite(self.minimum_effect) or not 0 <= self.minimum_effect < 1:
            raise ValueError('Minimum useful effect must be an absolute probability in [0,1)')


def binary_effect(xa, na, xb, nb, alpha=.05):
    """Newcombe difference CI; log risk-ratio CI only for nondegenerate counts."""
    if not (0 <= xa <= na and 0 <= xb <= nb and na > 0 and nb > 0):
        raise ValueError('Need valid binary counts in two nonempty groups')
    pa, pb = xa / na, xb / nb
    la, ua = wilson(xa, na, alpha)
    lb, ub = wilson(xb, nb, alpha)
    difference = pb - pa
    ci = [difference - math.hypot(pb - lb, ua - pa),
          difference + math.hypot(ub - pb, pa - la)]
    relative, relative_ci = (pb / pa - 1 if pa else None), None
    if 0 < xa < na and 0 < xb < nb:
        log_rr = math.log(pb / pa)
        half = norm.ppf(1 - alpha / 2) * math.sqrt(1 / xa - 1 / na + 1 / xb - 1 / nb)
        relative_ci = [math.expm1(log_rr - half), math.expm1(log_rr + half)]
    return dict(absolute_effect=difference, absolute_ci=ci,
                relative_effect=relative, relative_ci=relative_ci,
                p_value=float(fisher_exact([[xb, nb-xb], [xa, na-xa]]).pvalue),
                test='Two-sided Fisher exact',
                ci_method='Newcombe hybrid Wilson; relative CI: log risk ratio when nondegenerate',
                alpha=alpha)


def analyze(payload):
    plan = Plan(**payload['plan'])
    plan.validate()
    blockers, warnings = [], []
    assignments, duplicate_assignments = {}, 0
    for row in payload['assignments']:
        user, arm, at = row['user_id'], row['variant'], row['assigned_at_ms']
        if not isinstance(user, str) or not user or arm not in ARMS or type(at) is not int:
            raise ValueError('Invalid assignment row')
        if at > plan.as_of_ms:
            continue  # never inspect future assignments
        if not plan.enrollment_start_ms <= at < plan.enrollment_end_ms:
            blockers.append('assignment_outside_enrollment')
            continue
        if user in assignments:
            duplicate_assignments += 1
            if assignments[user] != row:
                blockers.append('conflicting_assignment')
            continue
        assignments[user] = row

    def canonicalize(rows, source=False):
        events, duplicates = {}, 0
        for row in rows:
            at = row['occurred_at_ms']
            received = row.get('received_at_ms', at)
            if type(at) is not int or type(received) is not int or at < 0 or received < at:
                raise ValueError('Invalid event/receipt timestamp')
            if at > plan.as_of_ms or (not source and received > plan.as_of_ms):
                continue
            event_id = row['event_id']
            if not isinstance(event_id, str) or not event_id:
                raise ValueError('Event IDs must be nonempty strings')
            user, kind = row['user_id'], row['kind']
            if kind not in ('impression', 'click', 'order'):
                raise ValueError('Unknown event kind')
            if user not in assignments:
                blockers.append('event_without_assignment')
            elif at < assignments[user]['assigned_at_ms']:
                blockers.append('event_before_assignment')
            if kind == 'order' and (not isinstance(row.get('order_id'),str) or not row['order_id']):
                blockers.append('order_without_id')
            # Retries can arrive at different times but must retain the business payload.
            business = {k: v for k, v in row.items() if k != 'received_at_ms'}
            if event_id in events:
                duplicates += 1
                if events[event_id] != business:
                    blockers.append('conflicting_event_id')
            else:
                events[event_id] = business
        return events, duplicates

    delivered, duplicates = canonicalize(payload['events'])
    order_owners, order_times = {}, {}
    buyers = set()
    for row in delivered.values():
        if row['kind'] != 'order' or row['user_id'] not in assignments:
            continue
        owner = order_owners.setdefault(row.get('order_id'), row['user_id'])
        if owner != row['user_id']:
            blockers.append('order_shared_by_users')
        original_time = order_times.setdefault(row.get('order_id'),row['occurred_at_ms'])
        if original_time != row['occurred_at_ms']:
            blockers.append('conflicting_order_time')
        start = assignments[row['user_id']]['assigned_at_ms']
        if start <= row['occurred_at_ms'] < start + plan.followup_days * DAY:
            buyers.add(row['user_id'])

    delivery_checks = []
    if 'source_events' in payload:
        source, _ = canonicalize(payload['source_events'], source=True)
        buckets = {}
        for event_id, row in source.items():
            if row['occurred_at_ms'] > plan.data_complete_through_ms:
                continue
            user = row['user_id']
            if user not in assignments:
                continue
            key = (assignments[user]['variant'], row['kind'])
            bucket = buckets.setdefault(key, dict(source=0, missing=0))
            bucket['source'] += 1
            if event_id not in delivered:
                bucket['missing'] += 1
                if row['kind'] == 'order':
                    blockers.append('missing_orders')
                else:
                    warnings.append('missing_diagnostic_events')
            elif row != delivered[event_id]:
                blockers.append('source_payload_mismatch')
        if any(event_id not in source for event_id in delivered):
            blockers.append('delivery_without_source')
        delivery_checks = [dict(variant=a, kind=k, **v, loss_rate=v['missing']/v['source'])
                           for (a, k), v in sorted(buckets.items())]
    else:
        warnings.append('no_independent_source_ledger')

    counts = Counter(row['variant'] for row in assignments.values())
    total = sum(counts.values())
    srm_p = float(binomtest(counts['treatment'], total, plan.treatment_share).pvalue) if total else None
    if srm_p is not None and srm_p < plan.srm_alpha:
        blockers.append('sample_ratio_mismatch')
    if not all(counts[a] for a in ARMS):
        blockers.append('empty_variant')
    mature = {u for u, a in assignments.items()
              if a['assigned_at_ms'] + plan.followup_days * DAY <= plan.data_complete_through_ms}
    # Enrollment completion alone is insufficient: follow up even the last possible entrant.
    if plan.as_of_ms < plan.enrollment_end_ms:
        blockers.append('enrollment_not_finished')
    if (len(mature) != total or
            plan.data_complete_through_ms < plan.enrollment_end_ms + plan.followup_days * DAY):
        blockers.append('followup_or_delivery_incomplete')
    groups = []
    for arm in ARMS:
        users = {u for u, a in assignments.items() if a['variant'] == arm}
        n, x = len(users), len(users & buyers)
        groups.append(dict(variant=arm, assigned=n, observed_buyers=x,
                           mature=len(users & mature), conversion=x/n if n else None))
    blockers = sorted(set(blockers))
    result = dict(plan=asdict(plan), provenance=payload.get('provenance', 'USER-SUPPLIED INPUT'),
                  groups=groups, srm=dict(p_value=srm_p, alpha=plan.srm_alpha,
                                         expected_treatment_share=plan.treatment_share),
                  quality=dict(blockers=blockers, warnings=sorted(set(warnings)),
                               duplicate_deliveries=duplicates,
                               duplicate_assignments=duplicate_assignments, delivery=delivery_checks),
                  effect=None, decision='not_analyzable' if blockers else 'inconclusive')
    if not blockers:
        a, b = groups
        effect = binary_effect(a['observed_buyers'], a['assigned'],
                               b['observed_buyers'], b['assigned'], plan.alpha)
        lo, hi = effect['absolute_ci']
        if hi < 0:
            decision = 'evidence_of_harm'
        elif lo > plan.minimum_effect:
            decision = 'primary_metric_supports_useful_effect'
        elif hi < plan.minimum_effect:
            decision = 'useful_effect_not_supported_by_interval'
        else:
            decision = 'inconclusive'
        result.update(effect=effect, decision=decision)
    return result


def from_lab(db_path, run, plan):
    """Read an existing lab without creating it or including other replay runs."""
    uri = Path(db_path).resolve().as_uri() + '?mode=ro'
    with sqlite3.connect(uri, uri=True) as con:
        con.row_factory = sqlite3.Row
        assignments = [dict(user_id=r['visitor'], variant=r['variant'], assigned_at_ms=r['at_ms'])
                       for r in con.execute('SELECT * FROM assignments WHERE run=?', (run,))]
        def events(table):
            return [dict(event_id=r['event_id'], user_id=r['visitor'], kind=r['kind'],
                         occurred_at_ms=r['at_ms'], order_id=r['order_id'])
                    for r in con.execute(f"SELECT * FROM {table} WHERE run=? AND kind!='assignment'", (run,))]
        return dict(plan=asdict(plan), assignments=assignments, events=events('deliveries'),
                    source_events=events('source_events'), provenance=f'SYNTHETIC tracking lab: {run}; receipt times not logged')


def synthetic_cases(n_per_arm=4000):
    """Seeded, balanced randomized trial; no IDs or outcomes come from Retailrocket."""
    rng = np.random.default_rng(20261105)
    start, enrollment_days = 1_735_689_600_000, 14
    end = start + enrollment_days * DAY
    plan = Plan('synthetic-alternatives', start, end, end + 8*DAY, end + 8*DAY)
    arms = rng.permutation(['control']*n_per_arm + ['treatment']*n_per_arm)
    assignments, common, positive = [], [], []
    for i, arm in enumerate(arms):
        user = f'sim-{i}'
        at = start + int(rng.integers(0, enrollment_days * DAY))
        assignments.append(dict(user_id=user, variant=str(arm), assigned_at_ms=at))
        u = rng.random()
        event = dict(event_id=f'order-{i}', order_id=f'order-{i}', user_id=user,
                     kind='order', occurred_at_ms=at + int(rng.integers(0, 7*DAY)))
        if u < .05:
            common.append(event)
        if u < (.08 if arm == 'treatment' else .05):
            positive.append(event)
    def case(name, a, events, source=None, override=None):
        return dict(plan={**asdict(plan), 'experiment_id': name, **(override or {})},
                    assignments=a, events=events, source_events=events if source is None else source,
                    provenance='SYNTHETIC Bernoulli outcomes; seed=20261105; control p=.05')
    treatment = {a['user_id'] for a in assignments if a['variant'] == 'treatment'}
    kept = assignments[:]
    kept = [a for i, a in enumerate(kept) if a['variant'] == 'treatment' or i % 5 == 0]
    kept_users = {a['user_id'] for a in kept}
    return {
        'null': case('null', assignments, common),
        'positive': case('positive; true absolute effect=.03', assignments, positive),
        'srm': case('assignment-loss', kept, [e for e in common if e['user_id'] in kept_users]),
        'lost_orders': case('lost-orders', assignments,
                            [e for i, e in enumerate(positive) if e['user_id'] not in treatment or i % 2], positive),
        'immature': case('immature', assignments, positive, override={
            'as_of_ms': end+2*DAY, 'data_complete_through_ms': end+2*DAY}),
    }


def markdown(result):
    lines = ['# Анализ A/B-теста', '', f"**Источник:** {result['provenance']}", '',
             f"**Статус:** `{result['decision']}`", '',
             'Одна строка на назначенного пользователя; любая покупка в окне от назначения '
             'включительно до конца окна исключительно. Показы и клики не фильтруют знаменатель.', '',
             '| Группа | Назначено | Окно завершено | Наблюдаемые покупатели |',
             '|---|---:|---:|---:|']
    for g in result['groups']:
        lines.append(f"| {g['variant']} | {g['assigned']} | {g['mature']} | {g['observed_buyers']} |")
    lines += ['', f"SRM: p={result['srm']['p_value']}; порог={result['srm']['alpha']}.",
              f"Блокирующие проверки: {', '.join(result['quality']['blockers']) or 'нет'}.",
              f"Предупреждения: {', '.join(result['quality']['warnings']) or 'нет'}.",
              f"Повторных доставок: {result['quality']['duplicate_deliveries']}."]
    if result['effect']:
        e = result['effect']
        lines += ['', f"Разница: {100*e['absolute_effect']:.3f} п.п.; "
                  f"{100*(1-e['alpha']):g}%-й интервал: [{100*e['absolute_ci'][0]:.3f}; "
                  f"{100*e['absolute_ci'][1]:.3f}] п.п. Fisher p={e['p_value']:.6g}.",
                  f"Минимально полезный прирост: {100*result['plan']['minimum_effect']:.3f} п.п.",
                  f"Метод: {e['ci_method']}."]
        if e['relative_effect'] is not None:
            lines.append(f"Относительный прирост: {100*e['relative_effect']:.2f}%; "
                         f"интервал в долях: {e['relative_ci']}.")
    else:
        lines += ['', 'Числа выше предварительные. Эффект и p-value основного теста не публикуются до устранения блокировок.']
    lines += ['', 'Решение касается основной метрики. Автоматической рекомендации раскатки нет: '
              'защитные метрики, стоимость и качество подбора проверяются отдельно. '
              'Незначимый результат не доказывает нулевой эффект. '
              'Точный Fisher-тест и интервалы Newcombe не являются взаимно обратными процедурами.', '']
    return '\n'.join(lines)


def save(result, directory, name='ab_report'):
    directory = Path(directory)
    write_json(directory / f'{name}.json', result)
    (directory / f'{name}.md').write_text(markdown(result), encoding='utf-8')


def run_scenarios(directory=ROOT/'reports/ab'):
    results = {name: analyze(payload) for name, payload in synthetic_cases().items()}
    for name, result in results.items():
        save(result, directory, name)
    write_json(Path(directory)/'scenarios.json', results)
    return results
