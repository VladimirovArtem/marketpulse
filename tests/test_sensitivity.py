import duckdb
import pytest

from marketpulse.sensitivity import DAY, run, unknown_bounds


def test_common_population_time_boundaries_and_calendar(tmp_path):
    with duckdb.connect() as con:
        con.execute('CREATE TABLE property_history(item_id INT, property_ms BIGINT, property VARCHAR, value VARCHAR)')
        for item in range(2, 7):
            con.executemany('INSERT INTO property_history VALUES (?,?,?,?)', [
                (item,0,'available','1'), (item,0,'categoryid','A'), (item,30*DAY,'available','1')])
        con.execute('CREATE TABLE visitors(visitor_id INT,first_ms BIGINT,first_available INT,first_category VARCHAR,first_event VARCHAR)')
        con.executemany('INSERT INTO visitors VALUES (?,?,?,?,?)', [
            (1,DAY,0,'A','view'),(2,3*DAY,0,'A','view'),(3,3*DAY+1,0,'A','view'),
            (4,DAY,None,'A','view'),(5,DAY,1,'A','view'),(6,35*DAY,0,'A','view')])
        con.execute('CREATE TABLE events(visitor_id INT,ts_ms BIGINT,event VARCHAR)')
        con.executemany('INSERT INTO events VALUES (?,?,?)', [
            (1,2*DAY,'transaction'),(2,10*DAY,'transaction'),(4,3*DAY,'transaction'),
            (5,2*DAY,'transaction'),(6,35*DAY+1,'transaction'),(99,40*DAY,'view')])
        result = run(con,tmp_path,provenance='SYNTHETIC boundary fixture')
        def get(window, age, pop='common_14d'):
            return next(r for r in result['grid'] if (r['population'],r['window_days'],r['age_days'],r['min_alternatives']) == (pop,window,age,3))
        assert [get(w,7)['visitors'] for w in (1,7,14)] == [3,3,3]
        assert [get(w,7)['buyers'] for w in (1,7,14)] == [0,1,2]
        assert get(7,1)['visitors'] == 1
        assert get(7,3)['visitors'] == 2  # exact TTL included; one millisecond later excluded
        assert get(1,7,'window_mature')['visitors'] == 4
        assert get(1,7,'window_mature')['calendar_days'] == 39
        assert get(1,7)['ten_percent_total_days'] is None  # no purchases, not zero days
        assert len(result['grid']) == 54


def test_unknown_extreme_bounds_match_exhaustive_assignments():
    # Enumerate every split of unknown buyers and nonbuyers into availability=1.
    n0,b0,n1,b1,nu,bu = 10,1,12,3,6,2
    values=[]
    for buyers_to_one in range(bu+1):
        for nonbuyers_to_one in range(nu-bu+1):
            to_one=buyers_to_one+nonbuyers_to_one
            values.append((b1+buyers_to_one)/(n1+to_one) - (b0+bu-buyers_to_one)/(n0+nu-to_one))
    bounds=unknown_bounds((n0,b0),(n1,b1),(nu,bu))
    assert [bounds['lower'],bounds['upper']] == pytest.approx([min(values),max(values)])
