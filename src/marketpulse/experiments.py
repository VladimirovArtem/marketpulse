from .decision import cohorts
import numpy as np
from scipy.stats import norm
from .pipeline import ROOT,write_json
from .statistics import proportion_pvalue,ratio_mean_variance,sample_size,wilson

def run(con,reps=2000):
    if reps<100: raise ValueError('Use at least 100 repetitions')
    seed=20261029
    rng=np.random.default_rng(seed)
    users=con.execute('SELECT purchase_sessions,n_sessions FROM visitors WHERE n_sessions>0 ORDER BY visitor_id').fetchnumpy()
    y=users['purchase_sessions']; n=users['n_sessions']
    n_group=10000
    naive=[]; clustered=[]
    print(f'A/A: {reps} empirical user-bootstrap trials…',flush=True)
    for _ in range(reps):
        a=rng.integers(0,len(y),size=n_group); b=rng.integers(0,len(y),size=n_group)
        naive.append(float(proportion_pvalue(y[a].sum(),n[a].sum(),y[b].sum(),n[b].sum())))
        ra,va=ratio_mean_variance(y[a],n[a]); rb,vb=ratio_mean_variance(y[b],n[b])
        clustered.append(float(2*norm.sf(abs(rb-ra)/np.sqrt(va+vb))) if va+vb>0 else 1.)
    def summary(values):
        hits=int(np.sum(np.asarray(values)<.05))
        return dict(rate=hits/reps,ci=wilson(hits,reps),significant=hits)
    aa={'naive_sessions':summary(naive),'user_clustered':summary(clustered),
        'users_per_group':n_group,'population_users':len(y),
        'histogram':dict(edges=np.linspace(0,1,21).tolist(),
         naive=np.histogram(naive,bins=20,range=(0,1))[0].tolist(),
         clustered=np.histogram(clustered,bins=20,range=(0,1))[0].tolist())}

    eligible=cohorts(con)['three_fresh']
    p0=eligible['conversion']
    eligible_daily=eligible['daily_eligible_visitors']
    planned=sample_size(p0,.1)
    power=[]
    for fraction in [.25,.5,.75,1.,1.5,2.]:
        count=max(100,int(planned*fraction))
        xa=rng.binomial(count,p0,reps); xb=rng.binomial(count,p0*1.1,reps)
        vals=proportion_pvalue(xa,count,xb,count)
        power.append(dict(n_per_group=count,fraction=fraction,**summary(vals)))
    # Same generated trials for final-only and repeated peeking; no early stop in generation.
    per_look=max(100,int(planned/10)); looks=10
    a=np.cumsum(rng.binomial(per_look,p0,size=(reps,looks)),axis=1)
    b=np.cumsum(rng.binomial(per_look,p0,size=(reps,looks)),axis=1)
    ns=np.arange(1,looks+1)*per_look
    ps=proportion_pvalue(a,ns,b,ns)
    peeking=dict(final_only=summary(ps[:,-1]),any_of_ten=summary(ps.min(axis=1)),looks=looks,
        n_per_group=int(ns[-1]),
        curve=[dict(look=i+1,rate=float(np.mean(ps[:,:i+1].min(axis=1)<.05))) for i in range(looks)])
    result=dict(seed=seed,repetitions=reps,alpha=.05,aa=aa,power=power,peeking=peeking,
       plan=dict(baseline=p0,relative_lift=.1,absolute_lift=p0*.1,n_per_group=planned,
                 power=.8,allocation='50/50',
                 eligible_visitors=eligible['visitors'],daily_eligible_visitors=eligible_daily,
                 eligibility='First view of an unavailable item, with at least 3 other same-category items confirmed available within 7 days at entry; mature outcomes',
                 estimated_enrollment_days=float(2*planned/eligible_daily),
                 followup_days=7),
       provenance='SIMULATION. No treatment assignment or causal product effect exists in Retailrocket.')
    write_json(ROOT/'reports/experiments.json',result)
    print('A/A:',aa['naive_sessions'],aa['user_clustered'],'Peeking:',peeking['any_of_ten'],flush=True)
    return result
