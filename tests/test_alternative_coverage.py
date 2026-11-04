import duckdb
from marketpulse.coverage import SQL, run
from marketpulse.benchmark import BEFORE, differences

DAY = 86400000


def test_point_in_time_category_status_ttl_and_marts(tmp_path):
    with duckdb.connect() as db:
        db.execute('CREATE TABLE property_history(item_id INT, property_ms BIGINT, property VARCHAR, value VARCHAR)')
        db.executemany('INSERT INTO property_history VALUES (?,?,?,?)', [
            (1,0,'available','0'), (1,0,'categoryid','A'),  # entry item
            (2,0,'available','1'), (2,0,'categoryid','A'), (2,DAY*2,'categoryid','B'),
            (3,DAY,'available','1'), (3,0,'categoryid','A'), (3,2*DAY,'available','0'),
            (4,DAY,'available','1'), (4,DAY,'categoryid','A'), (4,2*DAY,'categoryid',None),
            (5,3*DAY,'available','1'), (5,0,'categoryid','A'),  # future candidate
            (6,0,'available','1'), (6,0,'categoryid','B'), (6,2*DAY,'available',None),
            (7,0,'available','1'), (7,DAY*2,'categoryid','A'),  # late category cannot refresh status
        ])
        db.execute('CREATE TABLE visitors(visitor_id INT, first_ms BIGINT, first_category VARCHAR, complete_7d BOOLEAN, first_event VARCHAR, first_available INT)')
        db.executemany('INSERT INTO visitors VALUES (?,?,?,?,?,?)', [
            (1,0,'A',True,'view',0),(2,DAY,'A',True,'view',0),(3,DAY+1,'A',True,'view',0),
            (4,DAY*2,'A',False,'view',0),(5,DAY*2,None,False,'view',0),(6,0,'B',True,'view',1),
            (7,DAY*2,'Z',False,'view',0),(8,DAY*2,'B',False,'view',0)])
        db.execute("""CREATE TABLE enriched_events AS SELECT visitor_id,first_ms ts_ms,1 item_id,'view' AS event FROM visitors
                      UNION ALL SELECT 2,86400000,10,'view'""")
        run(db,tmp_path)
        assert db.execute("""SELECT visitor_id,alternatives FROM alternative_entry_coverage
                          WHERE max_age_days=1 ORDER BY 1""").fetchall()==[(1,1),(2,3),(3,2),(4,0),(5,None),(7,0),(8,0)]
        assert db.execute("""SELECT alternatives FROM alternative_entry_coverage WHERE max_age_days=0
                             AND visitor_id IN(4,8) ORDER BY visitor_id""").fetchall()==[(1,),(1,)]
        assert db.execute('SELECT DISTINCT entry_item_id FROM alternative_entry_coverage WHERE visitor_id=2').fetchall()==[(1,)]
        expected=db.execute('SELECT * FROM alternative_weekly_coverage ORDER BY ALL').fetchall()
        assert db.execute('SELECT * FROM read_parquet(?) ORDER BY ALL',[str(tmp_path/'alternative_weekly.parquet')]).fetchall()==expected
        db.execute(SQL.read_text())
        assert db.execute('SELECT * FROM alternative_weekly_coverage ORDER BY ALL').fetchall()==expected

        db.execute('CREATE TEMP TABLE original_entries AS '+BEFORE.read_text())
        assert differences(db,'alternative_entry_coverage','original_entries')==0
        assert differences(db,'original_entries','alternative_entry_coverage')==0
