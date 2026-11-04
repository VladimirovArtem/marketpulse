"""Explicit statistical assumptions; no automatic causal interpretation."""
import math
import numpy as np
from scipy.stats import norm

def wilson(successes, total, alpha=.05):
    if total<=0: return [None,None]
    z=norm.ppf(1-alpha/2); p=successes/total
    center=(p+z*z/(2*total))/(1+z*z/total)
    half=z*math.sqrt(p*(1-p)/total+z*z/(4*total*total))/(1+z*z/total)
    return [0. if successes==0 else max(0.,center-half),
            1. if successes==total else min(1.,center+half)]

def proportion_pvalue(xa,na,xb,nb):
    """Two-sided pooled two-proportion z test, vectorized."""
    xa,na,xb,nb=map(np.asarray,(xa,na,xb,nb))
    pooled=(xa+xb)/(na+nb)
    se=np.sqrt(pooled*(1-pooled)*(1/na+1/nb))
    z=np.divide(xb/nb-xa/na,se,out=np.zeros_like(se,dtype=float),where=se>0)
    return 2*norm.sf(np.abs(z))

def ratio_mean_variance(numerator,denominator):
    """Ratio of totals; denominator clusters are independent users, not sessions.

    Delta-method variance of the estimator: s²(Y-rN)/(n*mean(N)²).
    """
    y=np.asarray(numerator,dtype=float); n=np.asarray(denominator,dtype=float)
    if len(y)<2 or np.sum(n)<=0: raise ValueError('Need >=2 independent clusters and positive denominator')
    ratio=y.sum()/n.sum()
    variance=np.var(y-ratio*n,ddof=1)/(len(y)*n.mean()**2)
    return float(ratio),float(variance)

def sample_size(p0,relative_lift=.1,alpha=.05,power=.8):
    p1=p0*(1+relative_lift)
    if not 0<p0<p1<1: raise ValueError('Require 0 < p0 < p1 < 1')
    average=(p0+p1)/2
    n=((norm.ppf(1-alpha/2)*math.sqrt(2*average*(1-average))+
        norm.ppf(power)*math.sqrt(p0*(1-p0)+p1*(1-p1)))/(p1-p0))**2
    return math.ceil(n)
