from pathlib import Path

import duckdb
import pytest

from marketpulse.funnel_audit import AUDIT_SQL, render_audit

DAY = 86_400_000
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def audit_db():
    con = duckdb.connect()
    con.execute('CREATE TABLE raw_events(timestamp BIGINT, visitorid BIGINT, event VARCHAR, itemid BIGINT, transactionid BIGINT)')
    con.execute('CREATE TABLE raw_properties(timestamp BIGINT, itemid BIGINT, property VARCHAR, value VARCHAR)')
    # Each visitor's timeline is independent; visitor 11 closes the observation window.
    paths = {
        1: [(0, 'view', 1), (1, 'addtocart', 1), (7*DAY-1, 'transaction', 2), (7*DAY, 'transaction', 1)],
        2: [(0, 'view', 1), (10, 'addtocart', 1), (10, 'transaction', 1)],
        3: [(0, 'addtocart', 1), (10, 'transaction', 1), (20, 'view', 1)],
        4: [(0, 'view', 2), (10, 'addtocart', 1), (20, 'transaction', 1)],
        5: [(0, 'view', 1), (10, 'transaction', 1)],
        6: [(0, 'addtocart', 1), (10, 'transaction', 1)],
        7: [(10, 'transaction', 1)],
        8: [(0, 'view', 1), (1, 'addtocart', 1), (7*DAY+1, 'transaction', 1)],
        9: [(0, 'view', 1), (1, 'addtocart', 1), (2, 'transaction', 1), (3, 'transaction', 2)],
        10: [(0, 'view', 1), (1, 'addtocart', 1), (2, 'transaction', 1), (DAY, 'transaction', 1)],
        11: [(20*DAY, 'transaction', 1)],
    }
    rows = [(t, user, event, item, t if event == 'transaction' else None)
            for user, path in paths.items() for t, event, item in path]
    con.executemany('INSERT INTO raw_events VALUES (?, ?, ?, ?, ?)', rows)
    for name in ('01_events.sql', '02_sessions.sql'):
        con.execute((ROOT / 'sql' / name).read_text())
    yield con
    con.close()


def test_session_partition_priority_and_strict_order(audit_db):
    audit_db.execute(AUDIT_SQL.read_text())
    classified = audit_db.execute('SELECT visitor_id, session_no, reason_rank FROM gap_sessions ORDER BY 1, 2').fetchall()
    assert classified == [(1, 2, 1), (2, 1, 2), (3, 1, 3), (4, 1, 4), (5, 1, 5),
                          (6, 1, 6), (7, 1, 7), (8, 2, 7), (10, 2, 1)]
    assert audit_db.execute('SELECT item_id FROM gap_sessions WHERE visitor_id=1').fetchone() == (1,)


def test_exact_lookback_boundary_and_multiple_purchases(audit_db):
    audit_db.execute(AUDIT_SQL.read_text())
    actual = audit_db.execute("""
        SELECT visitor_id, item_id, span_ms, view_session, cart_session FROM gap_evidence
        WHERE visitor_id IN (1, 8) ORDER BY visitor_id, item_id
    """).fetchall()
    assert actual == [(1, 1, 7*DAY, 1, 1), (1, 2, None, None, None), (8, 1, 7*DAY+1, 1, 1)]


def test_report_reconciles_and_reruns(audit_db):
    report = render_audit(audit_db)
    assert '| 7 суток | 2 | 22,22% |' in report
    assert '| Весь доступный журнал | 3 | 33,33% |' in report
    assert '**1** из 2 сессий' in report  # A prior order can reuse the same observed cart and view.
    assert render_audit(audit_db) == report
