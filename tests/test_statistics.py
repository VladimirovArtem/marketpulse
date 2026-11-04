import numpy as np
import pandas as pd
import pytest
from marketpulse.statistics import wilson,proportion_pvalue,ratio_mean_variance,sample_size
from marketpulse.model import temporal_split

def test_wilson_extremes():
    lo,hi=wilson(0,100)
    assert lo==0 and .03<hi<.04
    assert wilson(0,0)==[None,None]

def test_proportion_symmetry_and_null():
    assert proportion_pvalue(10,1000,10,1000)==1
    assert proportion_pvalue(10,1000,30,1000)==proportion_pvalue(30,1000,10,1000)
    assert proportion_pvalue(10,1000,30,1000)<.01

def test_cluster_variance_repeated_sessions():
    p,var=ratio_mean_variance([0,0,10,10],[10,10,10,10])
    assert p==.5
    assert var > p*(1-p)/40*10

def test_ratio_single_observation_per_user():
    y=np.array([0,0,0,1,1])
    p,var=ratio_mean_variance(y,np.ones(5))
    assert var==pytest.approx(np.var(y,ddof=1)/5)

def test_sample_size_behavior():
    assert sample_size(.01,.05)>sample_size(.01,.1)>sample_size(.01,.2)
    with pytest.raises(ValueError): sample_size(.99,.1)

def test_time_split_purges_boundary_labels():
    starts=pd.date_range('2025-01-01',periods=101,freq='D')
    df=pd.DataFrame({'session_start':starts,'session_end':starts+pd.Timedelta(hours=1)})
    df.loc[59,'session_end']=starts[61]
    tr,va,te,c1,c2=temporal_split(df)
    assert (tr.session_end<c1).all() and (va.session_end<c2).all()
    assert (te.session_start>=c2).all()
    assert 59 not in tr.index

def test_aa_calibration_bernoulli():
    rng=np.random.default_rng(1)
    p=proportion_pvalue(rng.binomial(10000,.02,3000),10000,rng.binomial(10000,.02,3000),10000)
    assert .035<float((p<.05).mean())<.065
