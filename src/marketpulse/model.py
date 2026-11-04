import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder,StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score,roc_auc_score,brier_score_loss,log_loss
from threadpoolctl import threadpool_limits
import joblib
from .pipeline import ROOT,write_json

NUMERIC=['hour','weekday','previous_sessions','previous_views','previous_purchase_sessions']
CATEGORICAL=['available','category']

def temporal_split(df):
    """Split by time and purge sessions whose labels cross either boundary."""
    start=df.session_start.min().normalize(); end=df.session_start.max().normalize()
    span=(end-start).days
    cut1=start+pd.Timedelta(days=int(span*.6)); cut2=start+pd.Timedelta(days=int(span*.8))
    train=df[(df.session_start<cut1)&(df.session_end<cut1)]
    valid=df[(df.session_start>=cut1)&(df.session_start<cut2)&(df.session_end<cut2)]
    test=df[df.session_start>=cut2]
    return train,valid,test,cut1,cut2

def metrics(y,p):
    order=np.argsort(-p,kind='stable')
    top=order[:max(1,int(.1*len(y)))]; base=float(np.mean(y))
    return dict(average_precision=float(average_precision_score(y,p)),
      roc_auc=float(roc_auc_score(y,p)),brier=float(brier_score_loss(y,p)),
      log_loss=float(log_loss(y,p)),prevalence=base,
      top_decile_lift=float(np.mean(np.asarray(y)[top])/base))

def train(con):
    df=con.execute('SELECT * FROM ml_features ORDER BY session_start,visitor_id,session_no').df()
    train_df,valid,test,cut1,cut2=temporal_split(df)
    full_train_rows=len(train_df)
    # Uniform sampling preserves base rate. No positive oversampling or class weights.
    if len(train_df)>250000: train_df=train_df.sample(n=250000,random_state=42)
    popular=train_df.category.value_counts().head(30).index.tolist()
    def features(part):
        x=part[NUMERIC+CATEGORICAL].copy()
        x['category']=x.category.where(x.category.isin(popular),'other')
        x['available']=x.available.astype(str)
        return x
    xtr,xva,xte=map(features,(train_df,valid,test))
    ytr,yva,yte=map(lambda p:p.target.to_numpy(),(train_df,valid,test))
    prep=lambda:ColumnTransformer([
        ('numeric',StandardScaler(),NUMERIC),
        ('categorical',OneHotEncoder(handle_unknown='ignore',sparse_output=False),CATEGORICAL)])
    candidates={
      'logistic':make_pipeline(prep(),LogisticRegression(max_iter=400,C=1.0)),
      'gradient_boosting':make_pipeline(prep(),HistGradientBoostingClassifier(
          max_iter=100,max_leaf_nodes=15,min_samples_leaf=50,l2_regularization=5,
          early_stopping=False,random_state=42))}
    results=[]; fitted={}; predictions={}
    with threadpool_limits(limits=4):
        for name,model in candidates.items():
            print(f'Training {name}: {len(train_df):,} sessions',flush=True)
            model.fit(xtr,ytr)
            val=model.predict_proba(xva)[:,1]; pred=model.predict_proba(xte)[:,1]
            results.append(dict(model=name,validation=metrics(yva,val),test=metrics(yte,pred)))
            fitted[name]=model; predictions[name]=pred
    winner=max(results,key=lambda r:r['validation']['average_precision'])['model']
    base=np.repeat(ytr.mean(),len(yte))
    baseline=metrics(yte,base); baseline['top_decile_lift']=None
    selected=predictions[winner]
    # Fixed probability bins make calibration directly interpretable.
    calibration=[]
    bins=[0,.005,.01,.02,.05,.1,.2,.5,1.000001]
    for lo,hi in zip(bins[:-1],bins[1:]):
        mask=(selected>=lo)&(selected<hi)
        if mask.sum(): calibration.append(dict(lower=lo,upper=min(1,hi),n=int(mask.sum()),
            predicted=float(selected[mask].mean()),observed=float(yte[mask].mean())))
    topmask=selected>=np.quantile(selected,.9)
    result=dict(selected=winner,models=results,baseline=baseline,calibration=calibration,
      split=dict(train_before=str(cut1),validation_before=str(cut2),test_through=str(df.session_start.max()),
        train_available=full_train_rows,train_used=len(train_df),validation=len(valid),test=len(test),
        purged=len(df)-full_train_rows-len(valid)-len(test)),
      features=NUMERIC+CATEGORICAL,train_sampling='Uniform cap of 250,000; seed=42',
      prediction_moment='First view of a session whose entry event is view',
      target='Any purchase during that complete session; not treatment response',
      limitations=['Returning visitor IDs may cross temporal splits; this matches deployment to returning users.',
        'Default models; no hyperparameter search. Selection uses validation average precision only.',
        'Probabilities are not calibrated on an additional held-out calibration set; inspect reliability bins.',
        'Availability is associative. Prediction is not uplift or incremental purchase probability.'])
    write_json(ROOT/'reports/model.json',result)
    joblib.dump(dict(model=fitted[winner],popular_categories=popular,features=NUMERIC+CATEGORICAL),
                ROOT/'data/processed/model.joblib')
    print('Selected:',winner,'Test:',[x['test'] for x in results if x['model']==winner][0],flush=True)
    return result
