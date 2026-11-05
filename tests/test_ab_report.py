from copy import deepcopy
from dataclasses import asdict

import pytest

from marketpulse.ab_report import DAY, Plan, analyze, binary_effect, from_lab, synthetic_cases
from tracking_lab.lab import START, connect, initialize, replay


@pytest.fixture(scope='module')
def cases():
    return synthetic_cases()


def test_seeded_trials_and_quality_gates(cases):
    null = analyze(cases['null'])
    positive = analyze(cases['positive'])
    assert null['effect']['absolute_ci'][0] < 0 < null['effect']['absolute_ci'][1]
    assert positive['decision'] == 'primary_metric_supports_useful_effect'
    for name, reason in [('srm', 'sample_ratio_mismatch'), ('lost_orders', 'missing_orders'),
                         ('immature', 'followup_or_delivery_incomplete')]:
        result = analyze(cases[name])
        assert reason in result['quality']['blockers']
        assert result['effect'] is None


def test_lab_adapter_preserves_itt_and_deduplicates(tmp_path):
    path = tmp_path/'lab.sqlite3'
    with connect(path) as db:
        initialize(db)
        replay(db)
    plan = Plan('lab', START, START+DAY, START+9*DAY, START+9*DAY)
    clean, faults = [analyze(from_lab(path, name, plan)) for name in ('clean', 'faults')]
    assert clean['groups'] == faults['groups']
    assert clean['effect'] == faults['effect']
    assert faults['quality']['duplicate_deliveries'] == 1
    assert faults['quality']['warnings'] == ['missing_diagnostic_events']
    assert [(g['assigned'], g['observed_buyers']) for g in faults['groups']] == [(6, 2), (6, 2)]


def test_followup_edges_and_receipt_watermark():
    plan = Plan('boundary', 100, 200, 10*DAY, 10*DAY)
    assignments = [dict(user_id=str(i), variant='control' if i < 3 else 'treatment', assigned_at_ms=100)
                   for i in range(6)]
    events = [dict(event_id=str(i), user_id=str(i), kind='order', order_id=str(i), occurred_at_ms=at)
              for i, at in enumerate([100, 100+7*DAY-1, 100+7*DAY])]
    result = analyze(dict(plan=asdict(plan), assignments=assignments, events=events))
    assert result['groups'][0]['observed_buyers'] == 2
    # Delivery has not arrived by the read; a source ledger detects the missing purchase.
    payload = dict(plan=asdict(plan), assignments=assignments, source_events=deepcopy(events),
                   events=[{**e, 'received_at_ms': 11*DAY} for e in events])
    assert analyze(payload)['effect'] is None
    # An early watermark must not finalize the experiment even when all visible rows are old.
    payload['plan']['data_complete_through_ms'] = 2*DAY
    assert 'followup_or_delivery_incomplete' in analyze(payload)['quality']['blockers']


def test_conflicts_orphans_and_shared_order_block_inference(cases):
    for defect, reason in [('arm', 'conflicting_assignment'), ('event', 'conflicting_event_id'),
                           ('orphan', 'event_without_assignment'), ('order', 'order_shared_by_users')]:
        p = deepcopy(cases['positive'])
        if defect == 'arm':
            a = p['assignments'][0]
            p['assignments'].append({**a, 'variant': 'treatment' if a['variant']=='control' else 'control'})
        elif defect == 'event':
            p['events'].append({**p['events'][0], 'occurred_at_ms': p['events'][0]['occurred_at_ms']+1})
        elif defect == 'orphan':
            p['events'].append({**p['events'][0], 'event_id': 'orphan', 'user_id': 'unknown'})
        else:
            p['events'][1]['order_id'] = p['events'][0]['order_id']
        result = analyze(p)
        assert reason in result['quality']['blockers']
        assert result['effect'] is None


def test_zero_purchases_have_nonzero_interval_and_no_infinite_relative_effect():
    result = binary_effect(0, 50, 0, 50)
    assert result['p_value'] == 1
    assert result['absolute_ci'][0] < 0 < result['absolute_ci'][1]
    assert result['relative_effect'] is None and result['relative_ci'] is None
    swapped = binary_effect(15, 100, 5, 100)
    forward = binary_effect(5, 100, 15, 100)
    assert swapped['absolute_ci'] == pytest.approx([-x for x in reversed(forward['absolute_ci'])])


def test_no_post_assignment_filtering_or_future_leakage(cases):
    p = deepcopy(cases['positive'])
    baseline = analyze(p)
    e = p['events'][0]
    p['events'].append({**e, 'event_id': 'future', 'order_id': 'future',
                        'occurred_at_ms': p['plan']['as_of_ms']+1})
    p['assignments'].append(dict(user_id='future', variant='treatment',
                                 assigned_at_ms=p['plan']['as_of_ms']+1))
    assert analyze(p)['groups'] == baseline['groups']
    assert sum(g['assigned'] for g in baseline['groups']) == len(p['assignments'])-1


def test_invalid_plan_is_rejected():
    with pytest.raises(ValueError, match='watermark'):
        Plan('bad', 0, 1, 10, 20).validate()


def test_same_order_cannot_move_into_the_followup_window(cases):
    p=deepcopy(cases['positive'])
    original=p['events'][0]
    p['events'].append({**original,'event_id':'another-delivery-key',
                        'occurred_at_ms':original['occurred_at_ms']+1})
    result=analyze(p)
    assert 'conflicting_order_time' in result['quality']['blockers']
    assert result['effect'] is None
