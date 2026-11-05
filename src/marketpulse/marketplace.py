"""Finite-population marketplace simulation with known all-on vs all-off truth.

This is a mechanism study, not a fitted model of Avito or Retailrocket.
The experimental unit for cluster inference is an independent local market.
"""
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from scipy.stats import norm, t

from .pipeline import ROOT, write_json
from .statistics import wilson


@dataclass(frozen=True)
class MarketConfig:
    markets: int = 40
    days: int = 5
    buyers_per_day: int = 100
    sellers_per_market: int = 25
    max_attempts: int = 3
    seed: int = 20261105


def population(config):
    if config.markets < 8 or config.markets % 2 or min(config.days,config.buyers_per_day,config.sellers_per_market,config.max_attempts)<1:
        raise ValueError('Need an even number of >=8 markets and positive dimensions')
    rng=np.random.default_rng(config.seed)
    markets=[]
    for _ in range(config.markets):
        weights=np.arange(1,config.sellers_per_market+1,dtype=float)**(-rng.uniform(.8,1.4))
        weights/=weights.sum()
        choices=rng.choice(config.sellers_per_market,
                           (config.days,config.buyers_per_day,config.max_attempts),p=weights)
        interest=rng.random((config.days,config.buyers_per_day))<rng.uniform(.6,.8)
        markets.append((choices,interest))
    return markets


def play(market,assignment,capacity,config):
    """Arrivals are fixed before assignment; one seller can accept capacity leads/day."""
    if capacity < 1:
        raise ValueError('Seller capacity must be positive')
    choices,interest=market
    assignment=np.asarray(assignment,dtype=bool).reshape(config.days,config.buyers_per_day)
    outcomes=np.zeros_like(assignment,dtype=bool)
    contacts=np.zeros(config.sellers_per_market,dtype=int)
    idle_slots, first_contact_sum, reached_slots=0,0.,0
    for day in range(config.days):
        remaining=np.full(config.sellers_per_market,capacity,dtype=int)
        first_contact=np.full(config.sellers_per_market,np.nan)
        accepted=np.zeros(config.sellers_per_market,dtype=int)
        for i in range(config.buyers_per_day):
            if not interest[day,i]:
                continue
            seen=set()
            attempts=config.max_attempts if assignment[day,i] else 1
            for seller in choices[day,i,:attempts]:
                if seller in seen:
                    continue
                seen.add(seller)
                contacts[seller]+=1
                if np.isnan(first_contact[seller]):
                    first_contact[seller]=(i+.5)*600/config.buyers_per_day
                if remaining[seller]>0:
                    remaining[seller]-=1
                    accepted[seller]+=1
                    outcomes[day,i]=True
                    break
        idle_slots+=int(np.sum(accepted==0))
        first_contact_sum+=float(np.nansum(first_contact))
        reached_slots+=int(np.sum(~np.isnan(first_contact)))
    return dict(outcomes=outcomes.ravel(),contacts=contacts,
                idle_seller_days=idle_slots,first_contact_sum=first_contact_sum,
                contacted_seller_days=reached_slots)


def summarize_market(results,config):
    buyers=config.markets*config.days*config.buyers_per_day
    seller_days=config.markets*config.days*config.sellers_per_market
    fulfilled=sum(int(r['outcomes'].sum()) for r in results)
    contacts=sum(int(r['contacts'].sum()) for r in results)
    top=max(1,int(np.ceil(.1*config.sellers_per_market)))
    top_contacts=sum(int(np.sort(r['contacts'])[-top:].sum()) for r in results)
    reached=sum(r['contacted_seller_days'] for r in results)
    return dict(buyers=buyers,qualified_contacts=fulfilled,buyer_success_rate=fulfilled/buyers,
                contact_requests=contacts,requests_per_buyer=contacts/buyers,
                seller_days_without_qualified_contact=sum(r['idle_seller_days'] for r in results)/seller_days,
                contact_share_top_10pct_sellers=top_contacts/contacts if contacts else None,
                contacted_seller_day_share=reached/seller_days,
                mean_minutes_to_first_contact_when_contacted=(sum(r['first_contact_sum'] for r in results)/reached if reached else None))


def cluster_interval(control_rates,treatment_rates):
    a,b=np.asarray(control_rates),np.asarray(treatment_rates)
    va,vb=np.var(a,ddof=1)/len(a),np.var(b,ddof=1)/len(b)
    delta=float(b.mean()-a.mean())
    if va+vb==0:
        return delta,[delta,delta]
    df=(va+vb)**2/(va**2/(len(a)-1)+vb**2/(len(b)-1))
    half=float(t.ppf(.975,df)*np.sqrt(va+vb))
    return delta,[delta-half,delta+half]


def run(directory=ROOT/'reports',reps=200,config=MarketConfig()):
    if reps<20:
        raise ValueError('Use at least 20 randomizations; inspect Monte Carlo uncertainty')
    markets=population(config)
    per_market=config.days*config.buyers_per_day
    rng=np.random.default_rng(config.seed+1)
    scenarios={}
    for name,capacity in [('scarce',1),('unconstrained',config.buyers_per_day)]:
        off=[play(m,np.zeros(per_market,dtype=bool),capacity,config) for m in markets]
        on=[play(m,np.ones(per_market,dtype=bool),capacity,config) for m in markets]
        baseline,treatment=summarize_market(off,config),summarize_market(on,config)
        truth=treatment['buyer_success_rate']-baseline['buyer_success_rate']
        control_rates=np.array([r['outcomes'].mean() for r in off])
        treatment_rates=np.array([r['outcomes'].mean() for r in on])
        estimates={'user':[],'market_cluster':[]}
        covered={'user':0,'market_cluster':0}
        widths={'user':[],'market_cluster':[]}
        for _ in range(reps):
            # Complete randomization of whole markets, held for every day.
            treated=np.zeros(config.markets,dtype=bool)
            treated[rng.choice(config.markets,config.markets//2,replace=False)]=True
            delta,ci=cluster_interval(control_rates[~treated],treatment_rates[treated])
            estimates['market_cluster'].append(delta)
            covered['market_cluster']+=int(ci[0]<=truth<=ci[1])
            widths['market_cluster'].append(ci[1]-ci[0])
            # Individual randomization shares exactly the same sellers/capacity.
            n=np.zeros(2,dtype=int); x=np.zeros(2,dtype=int)
            for j,m in enumerate(markets):
                assignment=rng.random(per_market)<.5
                # With no capacity constraint outcomes are identical under either arm.
                out=off[j]['outcomes'] if name=='unconstrained' else play(m,assignment,capacity,config)['outcomes']
                for arm in (0,1):
                    selected=assignment==arm
                    n[arm]+=int(selected.sum()); x[arm]+=int(out[selected].sum())
            rates=x/n
            delta=float(rates[1]-rates[0])
            half=float(norm.ppf(.975)*np.sqrt(np.sum(rates*(1-rates)/n)))
            ci=[delta-half,delta+half]
            estimates['user'].append(delta)
            covered['user']+=int(ci[0]<=truth<=ci[1])
            widths['user'].append(ci[1]-ci[0])
        methods={}
        for method,values in estimates.items():
            values=np.asarray(values)
            methods[method]=dict(mean_estimate=float(values.mean()),bias=float(values.mean()-truth),
                mc_se_mean=float(values.std(ddof=1)/np.sqrt(reps)),
                rmse=float(np.sqrt(np.mean((values-truth)**2))),
                coverage=covered[method]/reps,coverage_ci=wilson(covered[method],reps),
                mean_ci_width=float(np.mean(widths[method])),
                experimental_unit='buyer' if method=='user' else 'independent local market')
        scenarios[name]=dict(capacity_per_seller_per_day=capacity,truth=truth,
                             all_control=baseline,all_treatment=treatment,methods=methods)
        print(f'Marketplace {name}: true rollout effect {truth:.4f}, user bias {methods["user"]["bias"]:.4f}',flush=True)
    result=dict(provenance='SYNTHETIC mechanism simulation; not Avito or Retailrocket data',
                config=asdict(config),randomizations=reps,scenarios=scenarios,
                estimand='All-treatment minus all-control buyer success in this fixed synthetic population')
    directory=Path(directory)
    write_json(directory/'marketplace.json',result)
    lines=['# Эксперимент на двустороннем маркетплейсе', '',
           '**Все данные синтетические.** Модель иллюстрирует конкуренцию за ограниченное '
           'внимание продавца, не оценивает работу Авито. Объявление соответствует одному '
           'продавцу; его дневная ёмкость — число лидов, которые он может принять.', '',
           f"{config.markets} независимых рынков, по {config.sellers_per_market} продавцов, "
           f"{config.buyers_per_day} покупателей в день и {config.days} дней. "
           f"{reps} повторов назначения. Treatment после отказа из-за занятого продавца "
           f"пробует до {config.max_attempts-1} дополнительных кандидатов. Спрос, порядок прихода, "
           'интерес и кандидаты фиксируются до назначения. Покупатель получает не более '
           'одного принятого контакта. Между рынками покупатели и продавцы не переходят.', '',
           '**Что оцениваем.** Сначала проигрываем весь рынок без функции и весь рынок '
           'с функцией на одинаковом потоке. Разница долей покупателей с принятым контактом '
           '— известный эффект полной раскатки в этой конечной популяции. Затем сравниваем '
           'его с результатами двух схем эксперимента.', '',
           '| Ёмкость | Истинный эффект, п.п. | Схема | Средняя оценка, п.п. | Смещение, п.п. | Покрытие 95% CI |',
           '|---|---:|---|---:|---:|---:|']
    for name,s in scenarios.items():
        for method,m in s['methods'].items():
            lines.append(f"| {name} | {100*s['truth']:.3f} | {method} | {100*m['mean_estimate']:.3f} | "
                         f"{100*m['bias']:+.3f} | {100*m['coverage']:.1f}% "
                         f"[{100*m['coverage_ci'][0]:.1f}; {100*m['coverage_ci'][1]:.1f}] |")
    lines += ['', 'Пользовательская схема использует обычный независимый интервал двух долей. '
              'При конкуренции это намеренно наивный анализ: пользователи разных групп '
              'влияют на свободную ёмкость одних и тех же продавцов. Кластерная схема '
              'назначает половину рынков целиком; интервал Welch считается по рыночным '
              'долям, а не по тысячам покупателей. Покрытие оценивается относительно эффекта '
              'полной раскатки; пользовательский тест при 50% насыщении может отвечать на '
              'другой вопрос. Поэтому смещение включает несоответствие целевой величины.', '',
              '| Сценарий / политика | Принятые контакты | Покупатели с успехом | Дни продавцов без принятого контакта | Контактов на покупателя |',
              '|---|---:|---:|---:|---:|']
    for name,s in scenarios.items():
        for policy in ('all_control','all_treatment'):
            m=s[policy]
            lines.append(f"| {name} / {policy} | {m['qualified_contacts']} | {100*m['buyer_success_rate']:.2f}% | "
                         f"{100*m['seller_days_without_qualified_contact']:.2f}% | {m['requests_per_buyer']:.3f} |")
    lines += ['', 'В JSON также находятся концентрация обращений у верхних 10% продавцов '
              '(округление вверх внутри каждого рынка), доля дней с обращением и среднее '
              'время первого обращения среди дней, когда оно было. Дни без обращения '
              'не получают искусственное нулевое время. День в модели длится 600 минут.', '',
              '**Ограничения.** Предпочтения не обучены на реальном поведении, продавцы '
              'не меняют цены и ёмкость, возвраты и качество диалога не моделируются. '
              'Границы рынков полностью изолированы по построению: в реальности это нужно '
              'обосновать и проверить. У кластерного дизайна меньше независимых единиц. '
              'Нельзя переносить численные эффекты или обещать универсальное преимущество '
              'кластеризации. Seed и число повторов находятся в JSON.', '',
              '[Результаты и обе стороны рынка](marketplace.json) · '
              '[Исследование о взаимовлиянии групп](https://digitaleconomy.stanford.edu/publication/interference-bias-and-variance-in-two-sided-marketplace-experimentation-guidance-for-platforms/)', '']
    (directory/'marketplace.md').write_text('\n'.join(lines),encoding='utf-8')
    return result
