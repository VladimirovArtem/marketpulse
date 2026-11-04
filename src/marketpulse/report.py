import json
import math
import shutil
from .pipeline import ROOT,write_json

def pct(x): return f'{100*x:.2f}%'
def number(x): return f'{x:,.0f}'.replace(',',' ')

def render():
    bundle={name:json.loads((ROOT/'reports'/f'{name}.json').read_text())
            for name in ['data_quality','analysis','experiments','model']}
    q,a,e,m=[bundle[k] for k in ['data_quality','analysis','experiments','model']]
    unavailable=next(x for x in a['availability'] if x['available']==0)
    available=next(x for x in a['availability'] if x['available']==1)
    unknown=next(x for x in a['availability'] if x['available'] is None)
    s=a['standardized']; plan=e['plan']; best=next(x for x in m['models'] if x['model']==m['selected'])
    report=f'''# MarketPulse — исследование и решение

**Статус:** законченный учебный анализ публичных данных. Реальный продуктовый эксперимент не проводился.
**Данные:** Retailrocket, {q['start'][:10]} — {q['end'][:10]}, UTC. Это история интернет-магазина 2015 года, не данные Авито.

## Решение для продуктовой команды

Приоритетная гипотеза для прототипирования: на странице недоступного товара показывать доступные альтернативы той же категории. Наблюдаемая связь достаточна, чтобы исследовать проблему, но не обосновывает раскатку функции или обещание роста продаж.

Для посетителей, чья первая наблюдаемая сессия начинается с просмотра недоступного товара, конверсия в любую покупку за 7 дней равна **{pct(unavailable['conversion'])}**. Для доступного — **{pct(available['conversion'])}**. Это разные группы пользователей и товаров, а не рандомизированные варианты.

**План теста блока замен.** Целевая аудитория — {number(plan['eligible_visitors'])} посетителей, у которых на входе было не менее трёх замен в той же категории с подтверждением наличия за неделю. Базовая конверсия равна {plan['baseline']*100:.3f}%. Для проверки относительного прироста +10% нужно **{number(plan['n_per_group'])} посетителей на вариант**, или **{math.ceil(plan['estimated_enrollment_days'])} дней набора и ещё 7 дней наблюдения**. При историческом потоке сначала стоит проверить качество замен и собрать данные об экономике. [Решение для команды](../docs/product_decision.md)

## 1. Данные и качество

| Показатель | Значение |
|---|---:|
| Исходные события | {number(q['raw_events'])} |
| После удаления точных дублей | {number(q['clean_events'])} |
| Удалено дублей | {q['duplicates_removed']} |
| Идентификаторы посетителей | {number(q['visitors'])} |
| Полные наблюдаемые сессии | {number(a['overview']['complete_sessions'])} |
| Неизвестная доступность на уровне событий | {pct(q['availability_unknown']/q['clean_events'])} |
| Присоединения свойств из будущего | {q['future_property_joins']} |

Свойства присоединены ASOF по последней записи с timestamp ≤ времени события. Неизвестные значения не заполнены состояниями из будущего. Статус — последний известный по журналу изменений, а не гарантированное состояние склада в реальном времени.

У {a['traffic_audit']['visitors_above_1000']} visitor ID более 1000 событий; на них приходится {pct(a['traffic_audit']['event_share_above_1000'])} событий. Автоматически объявлять их ботами или удалять после просмотра результата нельзя. Это отдельная задача расследования качества трафика.

## 2. Воронка

В пределах одной сессии и одного товара, со строгим порядком времён:

| Шаг | Сессии | От просмотревших |
|---|---:|---:|
| Просмотр | {number(a['overview']['viewed_sessions'])} | 100% |
| Затем добавление в корзину | {number(a['overview']['cart_sessions'])} | {pct(a['overview']['cart_sessions']/a['overview']['viewed_sessions'])} |
| Затем покупка | {number(a['overview']['ordered_purchase_sessions'])} | {pct(a['overview']['ordered_purchase_sessions']/a['overview']['viewed_sessions'])} |

Любую покупку содержат {number(a['overview']['any_purchase_sessions'])} сессий; {number(a['overview']['purchases_outside_funnel'])} из них не имеют полной наблюдаемой цепочки. Это ограничение логов/выбранной воронки, а не доказательство потери покупок. Сессия разделяется при перерыве >30 минут; хвост без 30 минут наблюдения исключён.

## 3. Доступность и покупка за 7 дней

Одна строка на посетителя. Только первый наблюдаемый вход через view, с полным 7-дневным окном. Первая наблюдаемая активность не равна регистрации или первому визиту за всё время.

| Последний известный статус | Посетители | Покупатели | Конверсия | 95% Wilson CI |
|---|---:|---:|---:|---|
| Недоступен | {number(unavailable['visitors'])} | {number(unavailable['buyers'])} | {pct(unavailable['conversion'])} | {pct(unavailable['ci'][0])}–{pct(unavailable['ci'][1])} |
| Доступен | {number(available['visitors'])} | {number(available['buyers'])} | {pct(available['conversion'])} | {pct(available['ci'][0])}–{pct(available['ci'][1])} |
| Неизвестно | {number(unknown['visitors'])} | {number(unknown['buyers'])} | {pct(unknown['conversion'])} | {pct(unknown['ci'][0])}–{pct(unknown['ci'][1])} |

После стандартизации по категории × неделе первого наблюдения: {pct(s['unavailable_rate'])} против {pct(s['available_rate'])}; разница **{100*s['difference']:.3f} п.п.**, 95% bootstrap CI {100*s['ci'][0]:.3f}–{100*s['ci'][1]:.3f} п.п.

Стандартизация использует общий состав страт, в каждой из которых ≥30 посетителей каждого статуса. Это {s['strata']} страт, {pct(s['share_of_known_visitors'])} посетителей с известным статусом. Интервал — условный биномиальный bootstrap с фиксированными весами, 2000 повторов. Он не учитывает неизвестный механизм пропусков или все источники смешения. Исходная и стандартизованная оценки относятся к разным совокупностям; трактовать изменение разницы как чистый эффект корректировки нельзя.

Ненаблюдаемые факторы: источник трафика, цена, намерение, качество карточки. Статистическая связь сохраняется, причинный вывод отсутствует.

## 4. Лаборатория экспериментов

Все результаты ниже — симуляции, seed={e['seed']}, {e['repetitions']} повторов. Интервалы отражают Monte Carlo неопределённость доли срабатываний, а не эффект функции.

| Проверка при нулевом эффекте | Ложные срабатывания |
|---|---:|
| Сессии считаются независимыми | {pct(e['aa']['naive_sessions']['rate'])} |
| Delta method с кластером по посетителю | {pct(e['aa']['user_clustered']['rate'])} |
| Один финальный тест бинарной метрики | {pct(e['peeking']['final_only']['rate'])} |
| Хотя бы один значимый результат из 10 просмотров | {pct(e['peeking']['any_of_ten']['rate'])} |

Первая пара использует независимые bootstrap-выборки посетителей из эмпирической совокупности (по 10 000 на группу), сохраняя число сессий и покупок внутри посетителя. Повторно выбранный ID трактуется как новая независимая копия кластера. Это оценка поведения метода в модели эмпирической популяции, не реальный A/A и не перестановочный тест на одной фиксированной выборке.

Кластерный метод здесь консервативен: его ошибка ниже номинальных 5%. Нельзя утверждать, что он идеально откалиброван. Вторая пара — отдельная биномиальная симуляция независимых пользователей с одинаковой базовой вероятностью и 10 равномерными просмотрами. Сравниваются одни и те же траектории.

При рассчитанной выборке симулированная мощность для эффекта +10% составляет {pct(next(x['rate'] for x in e['power'] if x['fraction']==1))}. Это проверка формулы планирования при её допущениях, не прогноз эффекта функции.

## 5. Дополнительный ML-компонент

Прогноз в момент первого события view: будет ли покупка в этой сессии. Признаки — час, день недели, доступность и категория на входе, только предшествующая история сессий. Текущие просмотры, добавления в корзину и покупки исключены.

Временные границы: обучение до {m['split']['train_before']}; validation до {m['split']['validation_before']}; test после этой даты. {m['split']['purged']} сессий на границах исключены из-за пересечения окон меток. Использовано {number(m['split']['train_used'])} равномерно выбранных обучающих сессий из {number(m['split']['train_available'])}; test — {number(m['split']['test'])}.

| Модель | AP на test | ROC-AUC | Brier | Log loss |
|---|---:|---:|---:|---:|
| Константная вероятность | {m['baseline']['average_precision']:.4f} | 0.5000 | {m['baseline']['brier']:.5f} | {m['baseline']['log_loss']:.5f} |
'''
    for row in m['models']:
        v=row['test']; report+=f"| {row['model']} | {v['average_precision']:.4f} | {v['roc_auc']:.4f} | {v['brier']:.5f} | {v['log_loss']:.5f} |\n"
    report+=f'''
Модель выбрана по validation AP: {m['selected']}. В верхнем дециле её оценок доля покупателей в {best['test']['top_decile_lift']:.2f} раза выше средней на test. Это концентрация наблюдаемых покупок, не дополнительный эффект воздействия. Часть visitor ID встречается по обе стороны временных границ — допустимо для сценария прогноза возвращающимся посетителям, но не доказывает перенос на новых пользователей. Интервалы качества ML не оценивались; сравнения описательные.

## Что говорить на интервью

«Я построил витрины на 2,76 млн событий, исследовал связь доступности с покупкой, проверил чувствительность к составу категорий и недель. Затем разработал план эксперимента и обнаружил, что тест небольшого эффекта на этой аудитории слишком долгий. В симуляциях показал ошибки наивного анализа повторных сессий и подсматривания. Дополнительно сравнил модели на временном holdout».

Нельзя говорить «увеличил продажи» или «провёл A/B-тест в магазине»: таких результатов в проекте нет.

Источник: [Retailrocket dataset](https://www.kaggle.com/datasets/retailrocket/ecommerce-dataset), CC BY-NC-SA 4.0. Код анализа и точные определения находятся в `sql/`, `src/marketpulse/` и `docs/methodology.md`.
'''
    (ROOT/'reports/research.md').write_text(report)
    write_json(ROOT/'reports/dashboard_data.json',bundle)
    dist=ROOT/'dashboard/dist'; dist.mkdir(parents=True,exist_ok=True)
    (dist/'data.js').write_text('window.MARKETPULSE = '+json.dumps(bundle,ensure_ascii=False,allow_nan=False)+';\n')
    shutil.copyfile(ROOT/'reports/dashboard_data.json',dist/'results.json')
    (dist/'research.md').write_text(report.replace('../docs/product_decision.md', 'decision.md'))
    memo = ROOT/'docs/product_decision.md'
    if memo.exists():
        # The local HTML dashboard also runs as a standalone static directory.
        text = memo.read_text().split('[Исходная когорта и окно покупки]')[0].rstrip()
        (dist/'decision.md').write_text(text+'\n')
    print('Report and dashboard data generated.',flush=True)
