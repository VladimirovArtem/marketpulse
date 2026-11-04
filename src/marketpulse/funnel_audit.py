"""Diagnose completed purchasing sessions that miss the original strict funnel."""
from .pipeline import ROOT, records
from .report import number

AUDIT_SQL = ROOT / 'sql/investigations/funnel_gaps.sql'
REASONS = {
    1: 'Полная цепочка по купленному товару пересекает границу сессии',
    2: 'В сессии цепочка складывается только при равных метках времени',
    3: 'Просмотр и корзина купленного товара есть в сессии, порядок не подходит',
    4: 'Просмотр и корзина в сессии есть, но не оба для одного купленного товара',
    5: 'В сессии есть просмотр, нет добавления в корзину',
    6: 'В сессии есть добавление в корзину, нет просмотра',
    7: 'В сессии зафиксированы только покупки',
}


def share(count, total):
    return f'{100 * count / total:.2f}%'.replace('.', ',') if total else '—'


def example_paths(con):
    examples = records(con, """
        SELECT * FROM gap_sessions
        QUALIFY row_number() OVER (
            PARTITION BY reason_rank ORDER BY n_events, purchase_ms, visitor_id, session_no
        ) = 1 ORDER BY reason_rank
    """)
    sections = []
    for row in examples:
        events = con.execute("""
            SELECT epoch_ms(ts_ms), session_no, item_id, event
            FROM session_events WHERE visitor_id = ? AND session_no = ?
            ORDER BY (event='transaction' AND ts_ms=? AND item_id=?) DESC,
                     CASE WHEN item_id=? AND ((event='view' AND ts_ms=?) OR (event='addtocart' AND ts_ms=?))
                          THEN 0 ELSE 1 END,
                     (item_id=?) DESC, ts_ms, event, item_id, transaction_id NULLS LAST
            LIMIT 8
        """, [row['visitor_id'], row['session_no'], row['purchase_ms'], row['item_id'],
              row['item_id'], row['view_ms'], row['cart_ms'], row['item_id']]).fetchall()
        shown = len(events)
        if row['reason_rank'] == 1:
            for step, kind in [('view', 'view'), ('cart', 'addtocart')]:
                session = row[f'{step}_session']
                if session != row['session_no']:
                    stamp = con.execute('SELECT epoch_ms(?::BIGINT)', [row[f'{step}_ms']]).fetchone()[0]
                    events.append((stamp, session, row['item_id'], kind))
        sections.extend([
            f"### {row['reason_rank']}. {REASONS[row['reason_rank']]}",
            f"Посетитель `{row['visitor_id']}`, сессия покупки `{row['session_no']}`, "
            f"купленный товар `{row['item_id']}`. Показано {shown} из {row['n_events']} событий сессии покупки.",
            '| Время UTC | Сессия | Товар | Событие |\n|---|---:|---:|---|\n' +
            '\n'.join(f"| {ts.isoformat(sep=' ', timespec='milliseconds')} | {session} | {item} | `{kind}` |"
                      for ts, session, item, kind in sorted(events))
        ])
    return sections


def render_audit(con):
    con.execute(AUDIT_SQL.read_text())
    total, strict = con.execute("""
        SELECT count(*), count(*) FILTER (WHERE ordered_purchase)
        FROM sessions WHERE complete_session AND purchased
    """).fetchone()
    outside = total - strict
    counts = dict(con.execute('SELECT reason_rank, count(*) FROM gap_sessions GROUP BY reason_rank').fetchall())

    # Use *all* purchases here: a session's illustrative purchase need not have its shortest span.
    sensitivity = records(con, """
        WITH per_session AS (
            SELECT visitor_id, session_no, min(span_ms) AS shortest_ms, min(purchase_ms) AS first_purchase,
                   count(DISTINCT item_id) AS item_count
            FROM gap_evidence GROUP BY visitor_id, session_no
        )
        SELECT count(*) FILTER (WHERE shortest_ms <= 86400000) AS day1,
               count(*) FILTER (WHERE shortest_ms <= 604800000) AS day7,
               count(*) FILTER (WHERE shortest_ms <= 2592000000) AS day30,
               count(shortest_ms) AS all_history,
               count(*) FILTER (WHERE item_count > 1) AS multi_item,
               count(*) FILTER (WHERE first_purchase < (SELECT min(ts_ms) FROM events) + 604800000) AS near_start
        FROM per_session
    """)[0]
    recovered = sensitivity['day7']
    if sum(counts.values()) != outside or recovered != counts.get(1, 0):
        raise ValueError('Funnel audit does not reconcile with the strict session funnel')

    # Check whether at least one candidate path starts after the preceding purchase of that item.
    no_repeat = con.execute("""
        WITH proofs AS (
            SELECT p.visitor_id, p.session_no, p.view_ms, t.ts_ms AS previous_purchase
            FROM (SELECT * FROM gap_evidence WHERE reason_rank=1) p
            ASOF LEFT JOIN (SELECT * FROM session_events WHERE event='transaction') t
              ON p.visitor_id=t.visitor_id AND p.item_id=t.item_id AND p.purchase_ms>t.ts_ms
        )
        SELECT count(*) FROM (
            SELECT DISTINCT visitor_id, session_no FROM proofs
            WHERE previous_purchase IS NULL OR previous_purchase < view_ms
        )
    """).fetchone()[0]
    mix = records(con, """
        SELECT n_views>0 AS has_view, n_carts>0 AS has_cart, count(*) AS n,
               count(*) FILTER (WHERE reason_rank=1) AS recovered
        FROM gap_sessions GROUP BY ALL ORDER BY has_view DESC, has_cart DESC
    """)
    evidence = ['| Признак по порядку проверки | Сессии | Доля |', '|---|---:|---:|']
    for rank, label in REASONS.items():
        n = counts.get(rank, 0)
        evidence.append(f'| {rank}. {label} | {number(n)} | {share(n, outside)} |')
    composition = ['| Есть просмотр | Есть добавление | Сессии | Из них с цепочкой за 7 суток |',
                   '|---|---|---:|---:|']
    for row in mix:
        v, c = ('Да' if row[k] else 'Нет' for k in ('has_view', 'has_cart'))
        composition.append(f"| {v} | {c} | {number(row['n'])} | {number(row['recovered'])} |")
    composition.append(f'| **Всего** | | **{number(outside)}** | **{number(recovered)}** |')
    no_cart = sum(r['n'] for r in mix if not r['has_cart'])
    both = sum(r['n'] for r in mix if r['has_cart'] and r['has_view'])
    both_recovered = sum(r['recovered'] for r in mix if r['has_cart'] and r['has_view'])
    windows = ['| Глубина поиска от покупки | Найдена строгая цепочка | Доля |', '|---|---:|---:|']
    for label, key in [('1 сутки', 'day1'), ('7 суток', 'day7'), ('30 суток', 'day30'), ('Весь доступный журнал', 'all_history')]:
        n = sensitivity[key]
        windows.append(f'| {label} | {number(n)} | {share(n, outside)} |')

    sections = [
        '# Покупки вне строгой воронки Retailrocket',
        f"В {number(total)} полных сессиях зарегистрирована покупка. В {number(strict)} из них есть "
        f"последовательность «просмотр → добавление в корзину → покупка» для одного товара внутри одной "
        f"сессии. Разбираем оставшиеся **{number(outside)} сессий ({share(outside, total)} покупающих)**.",
        f"При поиске по истории того же посетителя и товара за семь суток цепочка находится для "
        f"**{number(recovered)} сессий ({share(recovered, outside)})**. Для **{number(outside-recovered)} "
        f"({share(outside-recovered, outside)})** журнал в этом окне оставляет путь до покупки неподтверждённым.",
        '## Какие действия есть в сессии покупки',
        f"В {number(no_cart)} сессиях отсутствует запись о добавлении любого товара в корзину. "
        f"В {number(both)} встречаются оба вида действий. Чтобы связать их с покупкой, нужно сверить товар и время.",
        '\n'.join(composition),
        '## Что показывает сверка товара и времени',
        'Таблица разбивает все сессии на непересекающиеся группы. Сначала проверяем каждую покупку в сессии, '
        'затем выбираем первую применимую строку таблицы среди всех купленных товаров. '
        f"В {number(sensitivity['multi_item'])} сессиях куплены несколько разных товаров. Для первой группы "
        'достаточно одной подходящей цепочки. Строки 2–7 описывают оставшиеся наблюдаемые сочетания событий.',
        '\n'.join(evidence),
        f"Отдельно разберём {number(both)} сессий, где просмотр и корзина присутствуют. Для "
        f"{number(both_recovered)} из них помогает история предыдущих визитов. В {number(counts.get(2, 0))} "
        f"порядок неоднозначен из-за совпадения времени, в {number(counts.get(3, 0))} события купленного "
        f"товара идут в другом порядке, ещё в {number(counts.get(4, 0))} не совпадают товары.",
        '## Насколько важна глубина истории',
        'Знаменатель одинаков во всех строках. Просмотр ровно за указанное число суток до покупки включён. '
        'Между событиями допускается несколько визитов. Время каждого следующего шага строго больше предыдущего.',
        '\n'.join(windows),
        f"Даже по всему журналу для {number(outside-sensitivity['all_history'])} сессий "
        f"({share(outside-sensitivity['all_history'], outside)}) полной цепочки не видно. "
        f"У {number(sensitivity['near_start'])} сессий до первой покупки в сессии прошло меньше семи суток "
        'с начала лога. Их ранние действия могли остаться за левой границей данных.',
        f"Одно добавление может предшествовать нескольким заказам. Если исключить пути, в которых "
        f"между просмотром (включительно) и покупкой (исключительно) уже была другая покупка того же товара, "
        f"остаётся хотя бы один подходящий путь для **{number(no_repeat)}** "
        f"из {number(recovered)} сессий. Идентификатора корзины в данных нет.",
        '## Примеры путей',
        'Для каждой представленной группы выбран самый короткий пример по числу событий сессии покупки. '
        'При равенстве берём более раннюю покупку, затем меньший идентификатор посетителя и номер сессии. '
        'Для межсессионной цепочки добавлены найденные шаги из истории. Время приведено с точностью до миллисекунды. '
        'События с одной меткой времени нельзя упорядочить по этим логам.',
        *example_paths(con),
        '## Что делать с результатом',
        'В отчётности показывать рядом долю сессий с покупкой и прохождение строгой воронки. Для анализа отложенных '
        'покупок использовать отдельный показатель по посетителю и товару с явным окном. Для проверки гипотезы о '
        'потере событий потребуется сверка трекинга карточки и корзины с серверным журналом заказов. По имеющимся '
        'данным нельзя отделить прямое оформление, другой идентификатор посетителя и пропуск события.',
        '## Воспроизведение',
        'Из корня проекта на уже собранной базе выполнить `python run.py funnel-audit`. '
        'Для чистой установки сначала выполнить `python run.py build --download`. Общий запуск `all` также создаёт отчёт. '
        'SQL создаёт временные таблицы на соединении. В `gap_evidence` одна строка на посетителя, сессию, товар и '
        'миллисекунду покупки, в `gap_sessions` одна строка на сессию. Номер сессии локален для посетителя. '
        'Пауза более 30 минут начинает новую сессию. Правый незавершённый хвост исключён по исходному правилу проекта. '
        'Исходный набор и расчёт доступны по ссылкам. [Retailrocket](https://www.kaggle.com/datasets/retailrocket/ecommerce-dataset) · '
        '[SQL разбора](../sql/investigations/funnel_gaps.sql) · [Исходная воронка](../sql/02_sessions.sql)'
    ]
    return '\n\n'.join(sections) + '\n'


def run(con):
    report = render_audit(con)
    path = ROOT / 'reports/funnel_audit.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report, encoding='utf-8')
    print(f'Funnel audit written to {path}', flush=True)
