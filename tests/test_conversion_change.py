from datetime import date

import duckdb
import pytest

from marketpulse.conversion_change import decompose


@pytest.mark.parametrize('rows,expected', [
    ([('A',90,9,10,1),('B',10,9,90,81)], (.64,0,0)),
    ([('A',100,10,100,20)], (0,.1,0)),
    ([('A',10,2,0,0),('B',0,0,10,6)], (0,0,.4)),
    ([('A',10,1,20,6),('B',15,6,0,0),('C',0,0,5,2)], None),
])
def test_sql_decomposition_composition_within_and_missing_strata(rows,expected):
    before,after=date(2025,1,6),date(2025,1,13)
    with duckdb.connect() as con:
        con.execute('CREATE TABLE change_weekly(week DATE,category VARCHAR,availability INT,visitors INT,buyers INT)')
        for category,n0,b0,n1,b1 in rows:
            for week,n,b in [(before,n0,b0),(after,n1,b1)]:
                if n:
                    con.execute('INSERT INTO change_weekly VALUES(?,?,?,?,?)',[week,category,0,n,b])
        result=decompose(con,before,after)
        assert sum(result['components'].values()) == pytest.approx(result['change'])
        if expected:
            assert list(result['components'].values()) == pytest.approx(expected)
        backward=decompose(con,after,before)
        assert list(backward['components'].values()) == pytest.approx([-v for v in result['components'].values()])
