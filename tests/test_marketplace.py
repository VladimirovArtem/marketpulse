import numpy as np
import pytest

from marketpulse.marketplace import MarketConfig, cluster_interval, play, population, run


def test_capacity_conservation_and_unconstrained_negative_control():
    config=MarketConfig(markets=8,days=2,buyers_per_day=30,sellers_per_market=5)
    market=population(config)[0]
    n=config.days*config.buyers_per_day
    off=play(market,np.zeros(n,dtype=bool),1,config)
    on=play(market,np.ones(n,dtype=bool),1,config)
    assert off['outcomes'].sum() <= config.days*config.sellers_per_market
    assert on['outcomes'].sum() <= config.days*config.sellers_per_market
    assert on['contacts'].sum() >= on['outcomes'].sum()
    loose_off=play(market,np.zeros(n,dtype=bool),30,config)
    loose_on=play(market,np.ones(n,dtype=bool),30,config)
    np.testing.assert_array_equal(loose_off['outcomes'],loose_on['outcomes'])
    np.testing.assert_array_equal(loose_off['outcomes'],market[1].ravel())


def test_known_truth_and_cluster_unit(tmp_path):
    config=MarketConfig(markets=16,days=2,buyers_per_day=40,sellers_per_market=8)
    result=run(tmp_path,reps=30,config=config)
    s=result['scenarios']['scarce']
    assert s['truth'] == pytest.approx(s['all_treatment']['buyer_success_rate']-s['all_control']['buyer_success_rate'])
    assert result['scenarios']['unconstrained']['truth'] == 0
    assert s['methods']['market_cluster']['experimental_unit']=='independent local market'
    # Structural bias should dominate Monte Carlo uncertainty in this specified mechanism.
    assert s['methods']['user']['bias'] > .03
    assert abs(s['methods']['market_cluster']['bias']) < .02


def test_cluster_interval_uses_markets_and_handles_constant_rates():
    estimate,ci=cluster_interval([.1]*4,[.2]*4)
    assert estimate==pytest.approx(.1)
    assert ci==pytest.approx([.1,.1])
