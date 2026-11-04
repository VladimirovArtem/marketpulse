import numpy as np
import pandas as pd
from .pipeline import ROOT, records, write_json
from .statistics import wilson,ratio_mean_variance

def analyze(con):
    overview=records(con,"""SELECT count(*) AS complete_sessions,
      count_if(n_views>0) AS viewed_sessions, count_if(ordered_cart) AS cart_sessions,
      count_if(ordered_purchase) AS ordered_purchase_sessions,
      count_if(purchased) AS any_purchase_sessions,
      count_if(purchased AND NOT ordered_purchase) AS purchases_outside_funnel
      FROM sessions WHERE complete_session""")[0]
    segments=records(con,"""SELECT returning_observed, count(*) AS sessions,
      count_if(purchased) AS purchases, avg(purchased::INTEGER) AS conversion
      FROM sessions WHERE complete_session AND entry_event='view' GROUP BY ALL""")
    for s in segments:
        cluster=con.execute('''SELECT visitor_id,count(*) AS n,count_if(purchased) AS y
            FROM sessions WHERE complete_session AND entry_event='view' AND returning_observed=?
            GROUP BY visitor_id''',[s['returning_observed']]).fetchnumpy()
        rate,var=ratio_mean_variance(cluster['y'],cluster['n'])
        s['ci']=[max(0.,rate-1.96*np.sqrt(var)),min(1.,rate+1.96*np.sqrt(var))]
        s['ci_method']='User-clustered delta method'
    availability=records(con,"""SELECT first_available AS available, count(*) AS visitors,
      count_if(bought_7d) AS buyers, avg(bought_7d::INTEGER) AS conversion
      FROM visitors WHERE complete_7d AND first_event='view' GROUP BY ALL ORDER BY available NULLS LAST""")
    for row in availability: row['ci']=wilson(row['buyers'],row['visitors'])

    # Direct standardization to the pooled population of common category-week strata.
    df=con.execute('SELECT * FROM availability_cohorts').df()
    pivot=df.pivot(index=['category','week'],columns='available',values=['visitors','buyers']).dropna()
    common=pivot[(pivot[('visitors',0)]>=30)&(pivot[('visitors',1)]>=30)]
    standardized={ 'min_visitors_per_arm_per_stratum':30,'strata':len(common),
                   'method':'Pooled category × first-observed-week weights; descriptive association, not causal'}
    if len(common):
        n0=common[('visitors',0)].to_numpy(); n1=common[('visitors',1)].to_numpy()
        p0=common[('buyers',0)].to_numpy()/n0; p1=common[('buyers',1)].to_numpy()/n1
        w=(n0+n1)/np.sum(n0+n1)
        rng=np.random.default_rng(20261029)
        # Within-stratum binomial bootstrap; weights fixed; common support population only.
        draws=((rng.binomial(n1.astype(int),p1,size=(2000,len(w)))/n1-
                rng.binomial(n0.astype(int),p0,size=(2000,len(w)))/n0)*w).sum(axis=1)
        standardized.update(available_rate=float(w@p1),unavailable_rate=float(w@p0),
          difference=float(w@(p1-p0)),ci=np.quantile(draws,[.025,.975]).tolist(),
          covered_visitors=int(np.sum(n0+n1)),
          share_of_known_visitors=float(np.sum(n0+n1)/df.visitors.sum()))

    baseline=records(con,"""SELECT count(*) AS visitors, count_if(bought_7d) AS buyers,
       avg(bought_7d::INTEGER) AS rate, min(first_seen)::DATE AS first_day,
       max(first_seen)::DATE AS last_day FROM visitors WHERE complete_7d AND first_event='view'""")[0]
    baseline['ci']=wilson(baseline['buyers'],baseline['visitors'])
    baseline['daily_eligible_visitors']=baseline['visitors']/((baseline['last_day']-baseline['first_day']).days+1)
    categories=records(con,"""SELECT coalesce(entry_category,'unknown') AS category,
       count(*) AS sessions, count_if(purchased) AS purchases,
       avg(purchased::INTEGER) AS conversion FROM sessions
       WHERE complete_session AND entry_event='view' GROUP BY ALL
       ORDER BY sessions DESC LIMIT 15""")
    sensitivity=records(con,"""SELECT
       count(*) AS eligible, count_if(first_available=0) AS unavailable,
       count_if(first_available=1) AS available,
       count_if(first_available IS NULL) AS unknown
       FROM visitors WHERE complete_7d AND first_event='view'""")[0]
    traffic=records(con,'''WITH u AS (SELECT visitor_id,count(*) AS n FROM events GROUP BY visitor_id)
      SELECT max(n) AS max_events_per_visitor,quantile_cont(n,.99) AS p99_events,
      quantile_cont(n,.999) AS p999_events,count_if(n>1000) AS visitors_above_1000,
      sum(CASE WHEN n>1000 THEN n ELSE 0 END)::DOUBLE/sum(n) AS event_share_above_1000 FROM u''')[0]
    result=dict(overview=overview,traffic_audit=traffic,daily=records(con,'SELECT * FROM daily_metrics ORDER BY day'),
        segments=segments,availability=availability,standardized=standardized,
        baseline=baseline,categories=categories,sensitivity=sensitivity,
        retention=records(con,'SELECT * FROM retention ORDER BY cohort,week'))
    write_json(ROOT/'reports/analysis.json',result)
    print('Analysis:',overview,'Availability:',availability,flush=True)
    return result
