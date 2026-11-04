from contextlib import closing

import pytest

from tracking_lab.lab import (COMMON_ITEM, DAY, SOURCE_ITEM, connect, emit,
                              example_visitors, initialize, replay, snapshot, verify)


def test_replay_is_idempotent_and_detects_faults(tmp_path):
    path=tmp_path/'lab.sqlite3'
    with closing(connect(path)) as db, db:
        initialize(db)
        expected=replay(db)
        verify(expected)
    with closing(connect(path)) as db, db:
        initialize(db)
        assert replay(db)==expected
        assert snapshot(db,'manual',10*DAY)['groups']==[]


def test_itt_counts_distinct_buyers_and_respects_seven_day_boundary():
    with closing(connect(':memory:')) as db, db:
        initialize(db)
        users=example_visitors(4)['control']
        for user in users:
            emit(db,'manual',user,'assignment',user,SOURCE_ITEM,0)
        for i,t in enumerate([0, 7*DAY-1, 7*DAY]):
            emit(db,'manual',users[i],'order',str(i),COMMON_ITEM,t,fault='duplicate')
        assert snapshot(db,'manual',8*DAY)['groups']==[
            dict(variant='control',assigned=4,buyers=2,source_buyers=2,mature=4,mature_buyers=2)]
        early = snapshot(db,'manual',DAY)
        assert early['groups'] == [
            dict(variant='control',assigned=4,buyers=1,source_buyers=1,mature=0,mature_buyers=0)]
        assert max(event['at_ms'] for event in early['events']) <= DAY
        assert snapshot(db,'manual',-1)['groups'] == []


def test_lost_impression_order_retry_and_wrong_parent():
    with closing(connect(':memory:')) as db, db:
        initialize(db)
        user=example_visitors(1)['treatment'][0]
        emit(db,'manual',user,'assignment',user,SOURCE_ITEM,100)
        emit(db,'manual',user,'assignment',user,SOURCE_ITEM,200)
        impression=emit(db,'manual',user,'impression','v',SOURCE_ITEM,201,fault='drop')
        click=emit(db,'manual',user,'click','c','lamp-2',202,parent=impression)
        with pytest.raises(ValueError):
            emit(db,'manual',user,'order','o','lamp-1',203,parent=click)
        for _ in range(2):
            emit(db,'manual',user,'order','o','lamp-2',203,parent=click,fault='duplicate')
        quality={r['kind']:r for r in snapshot(db,'manual',300)['by_kind']}
        assert quality['impression']['missing']==1
        assert quality['order']['emitted']==1 and quality['order']['delivered']==2
        assert quality['assignment']['emitted']==1
        with pytest.raises(ValueError):
            emit(db,'manual',user,'order','o',COMMON_ITEM,300)
