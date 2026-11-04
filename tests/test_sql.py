from pathlib import Path
import duckdb
import pytest

ROOT=Path(__file__).resolve().parents[1]
BASE=1430697600000
DAY=86400000

@pytest.fixture(scope='module')
def con():
    c=duckdb.connect()
    c.execute('CREATE TABLE raw_events(timestamp BIGINT, visitorid BIGINT,event VARCHAR,itemid BIGINT,transactionid BIGINT)')
    rows=[(0,1,'view',10,None),(1000,1,'addtocart',10,None),(2000,1,'transaction',10,100),
      (0,1,'view',10,None), # exact duplicate
      (0,2,'view',20,None),(1000,2,'addtocart',21,None),(2000,2,'transaction',21,200),
      (0,3,'addtocart',10,None),(1000,3,'view',10,None),(2000,3,'transaction',10,300),
      (0,4,'view',10,None),(1800000,4,'view',10,None),(3600001,4,'view',10,None),(3600002,4,'transaction',10,400),
      (0,5,'view',30,None),(1200,5,'view',30,None),
      (0,6,'view',10,None),(0,6,'addtocart',10,None),(1000,6,'transaction',10,600),
      (23*DAY,8,'view',10,None),(24*DAY,8,'transaction',10,800),
      (30*DAY,99,'view',10,None)]
    c.executemany('INSERT INTO raw_events VALUES(?,?,?,?,?)',[(BASE+t,u,e,i,tr) for t,u,e,i,tr in rows])
    c.execute('CREATE TABLE raw_properties(timestamp BIGINT,itemid BIGINT,property VARCHAR,value VARCHAR)')
    props=[(-1000,10,'available','0'),(5000,10,'available','1'),(-1000,10,'categoryid','100'),
      (1000,30,'available','1'),(-1000,20,'available','1')]
    c.executemany('INSERT INTO raw_properties VALUES(?,?,?,?)',[(BASE+t,i,p,v) for t,i,p,v in props])
    for f in sorted((ROOT/'sql').glob('*.sql')): c.execute(f.read_text())
    yield c
    c.close()

def test_exact_dedup(con):
    assert con.execute('SELECT count(*) FROM raw_events').fetchone()[0]-con.execute('SELECT count(*) FROM events').fetchone()[0]==1

def test_asof_never_looks_ahead(con):
    assert con.execute('SELECT available FROM enriched_events WHERE visitor_id=5 ORDER BY ts_ms').fetchall()==[(None,),(1,)]
    assert con.execute('SELECT available FROM enriched_events WHERE visitor_id=1 AND event=\'view\'').fetchone()[0]==0

def test_funnel_same_item_order_and_ties(con):
    got=dict(con.execute('SELECT visitor_id,ordered_purchase FROM sessions WHERE visitor_id IN (1,2,3,6)').fetchall())
    assert got=={1:True,2:False,3:False,6:False}

def test_thirty_minute_boundary(con):
    assert con.execute('SELECT n_events FROM sessions WHERE visitor_id=4 ORDER BY session_no').fetchall()==[(2,),(2,)]

def test_history_excludes_current_outcome(con):
    assert con.execute('SELECT previous_views,previous_purchase_sessions,target FROM ml_features WHERE visitor_id=4 ORDER BY session_no').fetchall()==[(0,0,0),(2,0,1)]

def test_seven_day_followup_boundary(con):
    assert con.execute('SELECT complete_7d,bought_7d FROM visitors WHERE visitor_id=8').fetchone()==(True,True)
    assert con.execute('SELECT complete_7d FROM visitors WHERE visitor_id=99').fetchone()==(False,)

def test_last_session_censored(con):
    assert con.execute('SELECT complete_session FROM sessions WHERE visitor_id=99').fetchone()==(False,)
    assert con.execute('SELECT count(*) FROM ml_features WHERE visitor_id=99').fetchone()[0]==0

def test_retention_unobserved_is_null(con):
    assert con.execute('SELECT retained FROM retention ORDER BY cohort DESC,week DESC LIMIT 1').fetchone()==(None,)

def test_funnel_nested(con):
    assert con.execute('SELECT count(*) FROM sessions WHERE ordered_purchase AND NOT ordered_cart').fetchone()[0]==0
