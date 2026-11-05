#!/usr/bin/env python3
"""One-command demo. First run installs three pinned packages into .venv-demo."""
import argparse
import importlib.util
from pathlib import Path
import subprocess
import sys
import venv

ROOT=Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,default=ROOT/'data/demo')
    parser.add_argument('--no-install',action='store_true',help='Fail instead of bootstrapping dependencies (CI/offline)')
    args=parser.parse_args()
    if sys.version_info < (3,12):
        parser.error('The pinned demo dependencies require Python 3.12 or newer (tested on 3.13)')
    if any(importlib.util.find_spec(name) is None for name in ('duckdb','numpy','scipy')):
        if args.no_install:
            parser.error('Install requirements-demo.lock or use an environment with the project dependencies')
        target=ROOT/'.venv-demo'
        interpreter=target/('Scripts/python.exe' if sys.platform=='win32' else 'bin/python')
        if not interpreter.exists():
            venv.EnvBuilder(with_pip=True).create(target)
        ready=subprocess.run([str(interpreter),'-c','import duckdb, numpy, scipy'],
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
        if not ready:
            subprocess.run([str(interpreter),'-m','pip','install','--disable-pip-version-check',
                            '-r',str(ROOT/'requirements-demo.lock')],check=True)
        subprocess.run([str(interpreter),str(__file__),'--no-install','--output-dir',str(args.output_dir.resolve())],check=True)
        return
    sys.path.insert(0,str(ROOT/'src'))
    sys.path.insert(0,str(ROOT))
    from marketpulse.demo import run
    run(args.output_dir)


if __name__=='__main__':
    main()
