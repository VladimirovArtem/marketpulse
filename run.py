#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'src'))

def main():
    parser=argparse.ArgumentParser(description='MarketPulse reproducible analysis')
    parser.add_argument('command', choices=['all','build','analyze','experiments','model','report','funnel-audit','coverage','benchmark','decision'])
    parser.add_argument('--download',action='store_true')
    parser.add_argument('--raw-dir',type=Path,default=ROOT/'data/raw')
    parser.add_argument('--reps',type=int,default=2000)
    parser.add_argument('--cost', type=float, default=360000, help='Decision scenario: total rollout cost in RUB')
    parser.add_argument('--buyer-margin', type=float, default=1200, help='Contribution in RUB per incremental buyer')
    parser.add_argument('--horizon-days', type=int, default=365, help='Rollout horizon for break-even')
    parser.add_argument('--test-days', type=int, default=90, help='Maximum time to a test decision, including follow-up')
    args=parser.parse_args()
    from marketpulse.pipeline import build, download, write_json
    import duckdb
    db=ROOT/'data/processed/marketpulse.duckdb'
    if args.command == 'benchmark':
        from marketpulse.benchmark import run
        run(db)
        return
    if args.download: download(args.raw_dir)
    if args.command in ('all','build'):
        con, quality=build(args.raw_dir,db)
        print(quality,flush=True)
    else:
        con=duckdb.connect(str(db),read_only=args.command not in ('coverage','decision','experiments'))
    if args.command in ('all','analyze'):
        from marketpulse.analysis import analyze
        analyze(con)
    if args.command in ('all','funnel-audit'):
        from marketpulse.funnel_audit import run as audit_funnel
        audit_funnel(con)
    needs_coverage = args.command in ('decision','experiments') and not con.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_name='alternative_entry_coverage'"
    ).fetchone()[0]
    if args.command in ('all','coverage') or needs_coverage:
        from marketpulse.coverage import run as coverage
        coverage(con)
    if args.command in ('all','decision'):
        from marketpulse.decision import Economics, run as decide
        decide(con, Economics(args.cost,args.buyer_margin,args.horizon_days,args.test_days))
    if args.command in ('all','experiments'):
        from marketpulse.experiments import run
        run(con,args.reps)
    if args.command in ('all','model'):
        from marketpulse.model import train
        train(con)
    if args.command in ('all','report'):
        from marketpulse.report import render
        render()
    con.close()

if __name__=='__main__': main()
