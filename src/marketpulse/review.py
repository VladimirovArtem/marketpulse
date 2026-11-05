"""Portable review artifact and independent consistency checks for the five extensions."""
import json
import math
from html import escape
from pathlib import Path
import re

from .pipeline import ROOT, sha256, write_json


def load(directory,name):
    return json.loads((Path(directory)/name).read_text())


def summary(directory):
    ab=load(directory,'ab/scenarios.json')
    sensitivity=load(directory,'sensitivity.json')
    change=load(directory,'conversion_change.json')
    market=load(directory,'marketplace.json')
    baseline=sensitivity['baseline']
    scarce=market['scenarios']['scarce']
    return dict(provenance=sensitivity['provenance'],
        ab={k:v['decision'] for k,v in ab.items()},
        sensitivity=dict(visitors=baseline['visitors'],buyers=baseline['buyers'],
                         conversion=baseline['conversion'],ten_percent_days=baseline['ten_percent_total_days'],
                         scenarios=len(sensitivity['grid']),
                         common_feasible=sum(r['fits_deadline'] for r in sensitivity['grid'] if r['population']=='common_14d')),
        change={k:change[k] for k in ('before','after','before_rate','after_rate','change','components')},
        marketplace=dict(truth=scarce['truth'],user_bias=scarce['methods']['user']['bias'],
                         cluster_bias=scarce['methods']['market_cluster']['bias'],randomizations=market['randomizations']))


def render(directory):
    directory=Path(directory)
    s=summary(directory)
    ab=load(directory,'ab/scenarios.json')
    a,b,m=s['sensitivity'],s['change'],s['marketplace']
    names={'null':'Нулевой эффект','positive':'Заданный положительный эффект','srm':'Потеря назначений',
           'lost_orders':'Потеря заказов','immature':'Незавершённое наблюдение'}
    explanations={'inconclusive':'Интервал не позволяет сделать однозначный вывод',
                  'primary_metric_supports_useful_effect':'Нижняя граница эффекта выше полезного порога',
                  'sample_ratio_mismatch':'Распределение групп не соответствует плану',
                  'missing_orders':'Часть исходных заказов отсутствует в доставках',
                  'followup_or_delivery_incomplete':'Окно покупки или доставка данных ещё не завершены',
                  'useful_effect_not_supported_by_interval':'Верхняя граница ниже полезного порога',
                  'evidence_of_harm':'Интервал указывает на ухудшение'}
    rows=''.join(f'<tr><td>{names[name]}</td><td>{"Вывод доступен" if r["effect"] else "Вывод заблокирован"}</td>'
                 f'<td>{escape("; ".join(explanations.get(code,code) for code in (r["quality"]["blockers"] or [r["decision"]])))}</td></tr>' for name,r in ab.items())
    components=''.join(f'<tr><td>{label}</td><td>{b["components"][key]*100:+.4f} п.п.</td></tr>' for key,label in [
        ('composition','Состав аудитории'),('within_stratum','Конверсии внутри сегментов'),('entry_exit','Новые и исчезнувшие сегменты')])
    pct=lambda value: f'{value*100:.3f}%' if value is not None else '—'
    doc=f'''<!doctype html>
<html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>MarketPulse — исследование и проверка решений</title>
<style>
:root{{font-family:system-ui,sans-serif;color:#192d2a;background:#f3f2ed;line-height:1.6}}
*{{box-sizing:border-box}}body{{margin:0}}main{{max-width:1040px;margin:auto;padding:48px 28px 80px}}
header{{border-bottom:2px solid #294b41;padding-bottom:30px;margin-bottom:36px}}
.eyebrow{{font-size:12px;letter-spacing:.13em;text-transform:uppercase;color:#45675d}}
h1{{font-family:Georgia,serif;font-weight:normal;font-size:clamp(32px,5vw,52px);line-height:1.14;max-width:820px;margin:14px 0 18px}}
h2{{font-size:23px;font-weight:600;line-height:1.3;margin-top:0}}p{{max-width:84ch}}
section{{padding:28px 0;border-bottom:1px solid #c7ceca}}.note{{color:#576862;font-size:14px}}
a{{color:#075c4b;text-underline-offset:3px}}.links{{display:flex;gap:18px;flex-wrap:wrap;font-size:14px}}
.table-scroll{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;font-size:14px;margin:20px 0}}
th,td{{padding:11px 12px;text-align:left;border-bottom:1px solid #d3d9d5;vertical-align:top}}
th{{font-weight:600;color:#45675d}}td:last-child{{font-variant-numeric:tabular-nums}}.metric{{font-size:28px;color:#075c4b;font-weight:600}}
.strip{{display:flex;gap:36px;flex-wrap:wrap;margin:22px 0}}.strip p{{margin:0}}.strip small{{display:block;font-size:13px;color:#576862}}
footer{{margin-top:28px;font-size:13px;color:#576862}}@media(max-width:600px){{main{{padding:26px 18px}}th,td{{padding:10px 8px}}}}
</style><main>
<header><div class="eyebrow">MarketPulse / Product Analytics Lab</div>
<h1>От событий до решения,<br>которое можно проверить.</h1>
<p>Пять расширений проекта: анализ эксперимента, устойчивость вывода, расследование изменения конверсии,
модель двустороннего рынка и воспроизводимый запуск.</p>
<p class="note">Основное исследование на этой странице: <strong>{escape(s['provenance'])}</strong>.
A/B-сценарии и модель маркетплейса всегда синтетические. Реальный продуктовый эксперимент не проводился.</p></header>
<section><h2>01 / Можно ли анализировать эксперимент?</h2>
<p>Сначала проверяем назначения, доставки и завершённость наблюдения. Покупки считаются от всех назначенных пользователей,
даже если показ блока потерялся. Результат основной метрики сам по себе не разрешает раскатку.</p>
<div class="table-scroll"><table><thead><tr><th>Контрольный сценарий</th><th>Результат проверки</th><th>Причина / вывод</th></tr></thead><tbody>{rows}</tbody></table></div>
<div class="links"><a href="ab/positive.md">Пример отчёта</a><a href="ab/scenarios.json">Все расчёты JSON</a></div></section>
<section><h2>02 / Насколько решение зависит от допущений?</h2>
<p>Проверены {a['scenarios']} сочетания окна покупки, свежести наличия, числа альтернатив и правила наблюдаемости.
Для сравнения окон выделена одна общая аудитория с полными 14 сутками.</p>
<div class="strip"><p class="metric">{a['visitors']:,}<small>посетителей: ≥3 замены с наличием не старше 7 дней</small></p>
<p class="metric">{pct(a['conversion'])}<small>конверсия этой аудитории</small></p>
<p class="metric">{a['ten_percent_days'] or '—'}<small>дней для обнаружения +10%, включая наблюдение</small></p></div>
<p class="note">В узкой аудитории короткий тест может требовать огромного прироста для окупаемости.
Срок и экономический порог нужно читать вместе. Различия аудиторий не являются эффектом функции.</p>
<div class="links"><a href="sensitivity.md">Полная таблица и вывод</a><a href="sensitivity.json">Расчёты JSON</a></div></section>
<section><h2>03 / Что объясняет изменение конверсии?</h2>
<p>Недели {escape(b['before'])} → {escape(b['after'])}: <strong>{pct(b['before_rate'])} → {pct(b['after_rate'])}</strong>.
Выбрано самое заметное изменение между соседними полными неделями. Анализ разведочный.</p>
<table><thead><tr><th>Арифметический компонент</th><th>Вклад</th></tr></thead><tbody>{components}</tbody></table>
<p class="note">Компоненты точно складываются в общую разницу. Декомпозиция не устанавливает причины изменения.</p>
<div class="links"><a href="conversion_change.md">Записка для команды</a><a href="conversion_change.json">Все сегменты JSON</a></div></section>
<section><h2>04 / Что меняется, если спрос конкурирует за продавцов?</h2>
<p>В искусственном рынке ограничена дневная ёмкость продавца. Тестируем подбор альтернатив после занятого продавца.
Известный эффект полной раскатки сравнивается с двумя схемами назначения в {m['randomizations']} повторах.</p>
<table><thead><tr><th>При ограниченной ёмкости</th><th>Значение</th></tr></thead><tbody>
<tr><td>Истинный эффект полной раскатки в модели</td><td>{100*m['truth']:.3f} п.п.</td></tr>
<tr><td>Смещение пользовательской оценки относительно него</td><td>{100*m['user_bias']:+.3f} п.п.</td></tr>
<tr><td>Смещение оценки по независимым рынкам</td><td>{100*m['cluster_bias']:+.3f} п.п.</td></tr></tbody></table>
<p class="note">Кластеры изолированы по построению. Эти числа не прогнозируют результат Авито;
в реальном продукте независимость рынков потребуется обосновать.</p>
<div class="links"><a href="marketplace.md">Механизм и метрики продавцов</a><a href="marketplace.json">Результаты симуляции JSON</a></div></section>
<section><h2>05 / Как проверить самостоятельно?</h2>
<p>Из корня репозитория: <code>python3 demo.py</code>. Демонстрация использует небольшой синтетический набор,
работает отдельно от полного Retailrocket и создаёт такую же страницу с собственными результатами.</p>
<p class="note">Первая установка требует интернет для трёх зависимостей. Последующие запуски в готовом окружении
работают без загрузки данных. Проверка согласованности: <code>python run.py verify --output-dir reports</code>.</p></section>
<footer>MarketPulse · воспроизводимая продуктовая аналитика · происхождение каждого результата указано явно.</footer>
<script id="review-data" type="application/json">{json.dumps(s,ensure_ascii=False).replace('<','\\u003c')}</script>
</main></html>'''
    (directory/'review.html').write_text(doc,encoding='utf-8')
    return s


def verify(directory,historical=False):
    directory=Path(directory)
    checks=[]
    def require(condition,message):
        if not condition:
            raise ValueError(message)
        checks.append(message)
    ab=load(directory,'ab/scenarios.json')
    require(ab['positive']['decision']=='primary_metric_supports_useful_effect','Positive synthetic effect detected')
    e=ab['null']['effect']
    require(e['absolute_ci'][0]<=0<=e['absolute_ci'][1],'Null scenario interval contains zero')
    for case,reason in [('srm','sample_ratio_mismatch'),('lost_orders','missing_orders'),('immature','followup_or_delivery_incomplete')]:
        require(ab[case]['effect'] is None and reason in ab[case]['quality']['blockers'],f'{case}: inference blocked')
    sens=load(directory,'sensitivity.json')
    grid=sens['grid']
    require(len(grid)==54 and len({(r['population'],r['window_days'],r['age_days'],r['min_alternatives']) for r in grid})==54,'54 distinct sensitivity scenarios')
    for age in (1,3,7):
        for count in (1,3,5):
            rows=sorted([r for r in grid if (r['population'],r['age_days'],r['min_alternatives'])==('common_14d',age,count)],key=lambda r:r['window_days'])
            require(len({r['visitors'] for r in rows})==1 and [r['buyers'] for r in rows]==sorted(r['buyers'] for r in rows),f'Fixed audience and monotonic outcomes: age={age}, count={count}')
    require(all(0<=r['buyers']<=r['visitors'] and (r['conversion'] is None if not r['visitors'] else math.isclose(r['conversion'],r['buyers']/r['visitors'])) for r in grid),'Sensitivity rates reconcile with counts')
    change=load(directory,'conversion_change.json')
    require(math.isclose(sum(change['components'].values()),change['after_rate']-change['before_rate'],abs_tol=1e-12),'Decomposition reconciles with overall rate difference')
    for period in ('before','after'):
        suffix='0' if period=='before' else '1'
        n=sum(r['n'+suffix] for r in change['strata'])
        buyers=sum(r['b'+suffix] for r in change['strata'])
        require(n==change[period+'_n'] and math.isclose(buyers/n,change[period+'_rate'],abs_tol=1e-12),f'{period}: stratum counts reconcile')
    market=load(directory,'marketplace.json')
    for name,scenario in market['scenarios'].items():
        require(math.isclose(scenario['truth'],scenario['all_treatment']['buyer_success_rate']-scenario['all_control']['buyer_success_rate'],abs_tol=1e-12),f'{name}: known rollout effect reconciles')
        require(scenario['methods']['market_cluster']['experimental_unit']=='independent local market',f'{name}: cluster-level inference')
    require(market['scenarios']['unconstrained']['truth']==0,'Unconstrained negative control has zero true effect')
    if historical:
        decision=load(directory,'eligible_decision.json')['cohorts']['three_fresh']
        experiments=load(directory,'experiments.json')['plan']
        base=sens['baseline']
        require((decision['visitors'],decision['buyers'])==(base['visitors'],base['buyers']),'Sensitivity baseline matches original decision cohort')
        require(math.isclose(base['conversion'],experiments['baseline']) and base['visitors']==experiments['eligible_visitors'],'Experiment plan matches sensitivity baseline')
        dashboard=(ROOT/'dashboard/dist/data.js').read_text().strip()
        bundle=json.loads(dashboard.removeprefix('window.MARKETPULSE = ').removesuffix(';'))
        require(bundle['experiments']['plan']==experiments,'Existing frontend plan matches current analysis')
    page=(directory/'review.html').read_text()
    embedded=re.search(r'<script id="review-data" type="application/json">(.*?)</script>',page,re.S)
    require(embedded is not None and json.loads(embedded.group(1))==summary(directory),'Review page uses current report values')
    required=['sensitivity.md','conversion_change.md','marketplace.md','ab/positive.md']
    require(all((directory/p).is_file() for p in required),'All narrative report links exist')
    files=['sensitivity.json','conversion_change.json','marketplace.json','ab/scenarios.json','review.html']
    result=dict(status='passed',checks=checks,artifacts={p:sha256(directory/p) for p in files})
    write_json(directory/'verification.json',result)
    print(f'Artifact verification: {len(checks)} checks passed',flush=True)
    return result
