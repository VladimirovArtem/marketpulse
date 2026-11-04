"""Local experiment sandbox. Only the Python standard library is required."""
import hashlib
from pathlib import Path
import sqlite3

HERE = Path(__file__).resolve().parent
DAY = 86_400_000
START = 1_735_689_600_000  # 2025-01-01 00:00 UTC for the synthetic replay
VERSION = 'alternatives-v1'
SOURCE_ITEM = 'lamp-0'
ALTERNATIVES = {'lamp-1', 'lamp-2', 'lamp-3'}
COMMON_ITEM = 'mug-1'

FIELDS = """run TEXT NOT NULL, event_id TEXT NOT NULL, visitor TEXT NOT NULL,
    kind TEXT NOT NULL, item TEXT NOT NULL, parent_id TEXT, order_id TEXT, at_ms INTEGER NOT NULL"""
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS assignments (
    run TEXT NOT NULL, visitor TEXT NOT NULL, variant TEXT NOT NULL, at_ms INTEGER NOT NULL,
    PRIMARY KEY(run,visitor));
CREATE TABLE IF NOT EXISTS source_events ({FIELDS}, PRIMARY KEY(run,event_id),
    FOREIGN KEY(run,visitor) REFERENCES assignments(run,visitor));
CREATE TABLE IF NOT EXISTS deliveries ({FIELDS});
CREATE INDEX IF NOT EXISTS deliveries_id ON deliveries(run,event_id);
CREATE INDEX IF NOT EXISTS source_visitor ON source_events(run,visitor,kind,at_ms);
"""


def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


def initialize(db):
    db.executescript(SCHEMA + (HERE/'audit.sql').read_text())


def variant(visitor):
    digest = hashlib.sha256(f'{VERSION}/{visitor}'.encode()).digest()
    return ('control', 'treatment')[digest[0] % 2]


def emit(db, run, visitor, kind, token, item, now, *, parent=None, fault='none'):
    if fault not in {'none', 'duplicate', 'drop'} or (fault == 'drop' and kind != 'impression'):
        raise ValueError('Пропуск разрешён только для показа')
    event_id = f'{kind}:{token}'
    old = db.execute('SELECT * FROM source_events WHERE run=? AND event_id=?', (run,event_id)).fetchone()
    if old:
        if (visitor,kind,item,parent) != (old['visitor'],old['kind'],old['item'],old['parent_id']):
            raise ValueError('Этот ключ уже относится к другому действию')
        return event_id  # Retry of an API request does not generate a second business event.
    if kind == 'assignment':
        if item != SOURCE_ITEM or token != visitor or parent is not None:
            raise ValueError('Некорректный вход в эксперимент')
        db.execute('INSERT INTO assignments VALUES (?,?,?,?)', (run,visitor,variant(visitor),now))
    else:
        assigned = db.execute('SELECT at_ms,variant FROM assignments WHERE run=? AND visitor=?', (run,visitor)).fetchone()
        if not assigned or now < assigned['at_ms']:
            raise ValueError('Сначала требуется назначение варианта')
        arm = assigned['variant']
        if kind == 'impression':
            if arm != 'treatment' or item != SOURCE_ITEM or parent is not None:
                raise ValueError('Показ блока возможен только на тестовой карточке')
        elif kind in {'click', 'order'}:
            if kind == 'order' and item == COMMON_ITEM and parent is None:
                pass  # The common catalog route is available in both arms.
            else:
                ref = db.execute('SELECT * FROM source_events WHERE run=? AND event_id=? AND visitor=?',
                                 (run,parent,visitor)).fetchone()
                required = 'impression' if kind=='click' else 'click'
                if (arm!='treatment' or item not in ALTERNATIVES or not ref or ref['kind']!=required
                        or ref['at_ms']>now or (kind=='order' and ref['item']!=item)):
                    raise ValueError('Действие не связано с показом или выбранным товаром')
        else:
            raise ValueError('Неизвестное событие')
    record = (run,event_id,visitor,kind,item,parent,token if kind=='order' else None,now)
    db.execute('INSERT INTO source_events VALUES (?,?,?,?,?,?,?,?)', record)
    for _ in range({'none':1, 'duplicate':2, 'drop':0}[fault]):
        db.execute('INSERT INTO deliveries VALUES (?,?,?,?,?,?,?,?)', record)
    return event_id


def snapshot(db, run, as_of):
    # Both counts start from assignment, including visitors with no impression or click.
    groups = [dict(r) for r in db.execute("""
        SELECT variant,count(*) assigned,
               count(*) FILTER(WHERE first_order_ms<=:cutoff) buyers,
               count(*) FILTER(WHERE source_order_ms<=:cutoff) source_buyers,
               count(*) FILTER(WHERE at_ms+604800000<=:cutoff) mature,
               count(*) FILTER(WHERE at_ms+604800000<=:cutoff AND first_order_ms IS NOT NULL) mature_buyers
        FROM visitor_outcomes WHERE run=:run AND at_ms<=:cutoff GROUP BY variant ORDER BY variant
    """, {'cutoff': as_of, 'run': run})]
    by_kind = [dict(r) for r in db.execute("""
        SELECT kind,count(*) emitted,sum(copies) delivered,count(*) FILTER(WHERE copies>0) unique_received,
               count(*) FILTER(WHERE copies=0) missing,sum(max(0,copies-1)) extra
        FROM delivery_checks WHERE run=? AND at_ms<=? GROUP BY kind ORDER BY kind
    """, (run,as_of))]
    traces = [dict(r) for r in db.execute("""
        SELECT c.visitor,c.event_id,c.kind,c.at_ms,c.copies,a.variant,s.item,s.parent_id,s.order_id
        FROM delivery_checks c JOIN assignments a USING(run,visitor) JOIN source_events s USING(run,event_id)
        WHERE c.run=? AND c.at_ms<=? ORDER BY c.at_ms DESC,s.rowid DESC LIMIT 16
    """, (run,as_of))]
    return {'groups':groups, 'by_kind':by_kind, 'events':traces}


def example_visitors(per_arm):
    result = {'control':[], 'treatment':[]}
    i = 0
    while min(map(len,result.values())) < per_arm:
        visitor = f'demo-{i:02d}'
        arm = result[variant(visitor)]
        if len(arm)<per_arm:
            arm.append(visitor)
        i += 1
    return result


def replay(db):
    # Fixed inputs and IDs make this safe to run repeatedly in separate namespaces.
    for run in ('clean','faults'):
        for arm, visitors in example_visitors(6).items():
            for i, user in enumerate(visitors):
                t = START + i*100_000
                emit(db,run,user,'assignment',user,SOURCE_ITEM,t)
                if arm=='treatment':
                    impression = emit(db,run,user,'impression',user,SOURCE_ITEM,t+1000,
                                      fault='drop' if run=='faults' and i in (0,3) else 'none')
                    if i < 3:
                        click = emit(db,run,user,'click',user,'lamp-1',t+2000,parent=impression)
                        if i<2:
                            emit(db,run,user,'order',user,'lamp-1',t+3000,parent=click,
                                 fault='duplicate' if run=='faults' and i==0 else 'none')
                elif i<2:
                    emit(db,run,user,'order',user,COMMON_ITEM,t+3000)
                if i==0:  # a second distinct order from the same buyer
                    emit(db,run,user,'order',user+'-again',COMMON_ITEM,t+4000)
    return {run:snapshot(db,run,START+8*DAY) for run in ('clean','faults')}


def verify(result):
    clean, dirty = result['clean'], result['faults']
    if clean['groups'] != dirty['groups'] or len(clean['groups'])!=2:
        raise ValueError('Изменился состав групп или покупателей')
    for group in clean['groups']:
        if (group['assigned'],group['buyers'],group['source_buyers'],group['mature'],group['mature_buyers'])!=(6,2,2,6,2):
            raise ValueError('Неверный знаменатель или повторный учёт покупателя')
    expected = {'assignment':12,'impression':6,'click':3,'order':6}
    for run, frame in result.items():
        if {r['kind']:r['emitted'] for r in frame['by_kind']} != expected:
            raise ValueError('Исходные события не совпали со сценарием')
        for r in frame['by_kind']:
            missing = 2 if (run,r['kind'])==('faults','impression') else 0
            extra = 1 if (run,r['kind'])==('faults','order') else 0
            if (r['missing'], r['extra'], r['unique_received'], r['delivered']) != (
                    missing, extra, r['emitted']-missing, r['emitted']-missing+extra):
                raise ValueError('Диагностика не воспроизвела внесённые сбои')
