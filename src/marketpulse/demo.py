"""Small end-to-end run using the real SQL and analytical modules in an isolated directory."""
from dataclasses import asdict
from pathlib import Path
import shutil

from .ab_report import DAY, Plan, analyze, from_lab, run_scenarios, save
from .conversion_change import run as investigate
from .coverage import run as coverage
from .marketplace import MarketConfig, run as marketplace
from .pipeline import ROOT, build, write_json
from .review import load, render, verify
from .sensitivity import run as sensitivity


def run(directory=ROOT/'data/demo'):
    directory=Path(directory).resolve()
    # A demo must not overwrite either historical outputs or a checked-in source tree.
    if directory==ROOT or directory==ROOT/'reports' or ROOT/'reports' in directory.parents:
        raise ValueError('Use a separate demo directory, not the project or historical reports')
    raw=ROOT/'examples/mini_retail'
    expected=load(raw,'manifest.json')
    directory.mkdir(parents=True,exist_ok=True)
    con,quality=build(raw,directory/'demo.duckdb',reports=directory)
    try:
        if (quality['raw_events'],quality['clean_events'],quality['visitors']) != (
                expected['raw_events'],expected['unique_events'],expected['unique_visitors']):
            raise ValueError('Generated mart does not match the independent fixture manifest')
        coverage(con,directory,provenance=expected['provenance'])
        sensitivity(con,directory,provenance=expected['provenance'])
        investigate(con,directory,provenance=expected['provenance'])
        n=con.execute('SELECT count(*) FROM events').fetchone()[0]
        if any(con.execute(f'SELECT count(*) FROM {table}').fetchone()[0]!=n
               for table in ('enriched_events','session_events')):
            raise ValueError('A demo SQL join multiplied or removed events')
        baseline=load(directory,'sensitivity.json')['baseline']
        actual=con.execute("""SELECT count(*),count_if(v.bought_7d)
            FROM alternative_entry_coverage e JOIN visitors v USING(visitor_id)
            WHERE e.max_age_days=7 AND e.alternatives>=3 AND v.complete_7d""").fetchone()
        if actual!=(baseline['visitors'],baseline['buyers']):
            raise ValueError('Independent coverage and sensitivity eligibility disagree')
    finally:
        con.close()
    run_scenarios(directory/'ab')
    # Exercise the existing event producer and read-only adapter, not a parallel mock.
    from tracking_lab.lab import START, connect, initialize, replay, verify as verify_lab
    lab_path=directory/'tracking.sqlite3'
    with connect(lab_path) as lab:
        initialize(lab)
        verify_lab(replay(lab))
    plan=Plan('demo-lab',START,START+DAY,START+9*DAY,START+9*DAY)
    write_json(directory/'lab_plan.json',asdict(plan))
    for name in ('clean','faults'):
        save(analyze(from_lab(lab_path,name,plan)),directory/'ab','lab_'+name)
    marketplace(directory,reps=30,config=MarketConfig(markets=16,days=2,buyers_per_day=40,sellers_per_market=8))
    # Keep source links usable even when downloading only the CI demo artifact.
    for source in (ROOT/'sql').rglob('*.sql'):
        target=directory/'sources'/source.relative_to(ROOT)
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source,target)
    for report in directory.glob('*.md'):
        report.write_text(report.read_text().replace('../sql/','sources/sql/'),encoding='utf-8')
    render(directory)
    verify(directory)
    write_json(directory/'demo_manifest.json',dict(provenance=expected['provenance'],
        input=expected,checks=['CSV manifest matches mart','No event multiplication',
                              'Independent eligibility queries agree','Existing tracking lab replay and adapter verified']))
    print(f'Demo ready: {directory / "review.html"}',flush=True)
    return directory
