import math

import duckdb
import pytest

from marketpulse.decision import Economics, cohorts, duration, evaluate
from marketpulse.statistics import sample_size


def test_eligibility_is_pre_assignment_and_maturity_is_only_for_outcomes():
    with duckdb.connect() as db:
        db.execute("""CREATE TABLE visitors AS SELECT * FROM (VALUES
            (1, DATE '2024-01-01', 'view', true, true),
            (2, DATE '2024-01-03', 'view', true, false),
            (3, DATE '2024-01-03', 'view', true, true),
            (4, DATE '2024-01-10', 'view', false, true),
            (5, DATE '2024-01-03', 'view', true, true)
        ) t(visitor_id,first_seen,first_event,complete_7d,bought_7d)""")
        db.execute("""CREATE TABLE alternative_entry_coverage AS SELECT visitor_id,complete_7d,age AS max_age_days,
            CASE WHEN visitor_id=3 THEN NULL WHEN visitor_id=5 AND age=7 THEN 1 ELSE 3 END AS alternatives
            FROM visitors CROSS JOIN (VALUES(7),(0)) w(age)""")
        groups = cohorts(db)
    eligible = groups['three_fresh']
    assert (eligible['visitors'],eligible['buyers'],eligible['all_entries']) == (2,1,3)
    assert eligible['daily_eligible_visitors'] == 2/3  # middle day has zero traffic
    assert eligible['full_daily'] == 3/10
    assert groups['three_any_age']['buyers'] == groups['one_fresh']['buyers'] == 2
    assert groups['all_unavailable']['visitors'] == 4


def test_break_even_uses_full_rollout_and_deadline_reserves_followup():
    g = {'three_fresh':{'conversion':.002,'daily_eligible_visitors':3500}}
    inputs = Economics(cost=350000,buyer_margin=1000,horizon_days=100,test_days=30)
    result = evaluate(g,inputs)
    assert result['absolute_break_even'] == pytest.approx(.001)
    assert result['relative_break_even'] == pytest.approx(.5)
    assert result['deadline_n_per_arm'] == 23*3500//2
    plan = result['break_even']
    assert plan['n_per_group'] == sample_size(.002,.5)
    assert plan['total_days'] == math.ceil(2*plan['n_per_group']/3500)+7
    lift = result['deadline_lift']
    assert sample_size(.002,lift) <= result['deadline_n_per_arm'] < sample_size(.002,lift*(1-1e-8))
    assert duration(.002,.1,3500)==result['ten_percent']
    assert evaluate(g,Economics(cost=1e14))['break_even'] is None
    with pytest.raises(ValueError):
        evaluate(g,Economics(test_days=7))
