import csv
import json
import re

import pytest

from marketpulse.demo import run
from marketpulse.pipeline import ROOT, sha256
from marketpulse.review import verify


def test_small_end_to_end_run_isolated_reproducible_and_verified(tmp_path):
    published={p:sha256(p) for p in (ROOT/'reports').rglob('*.json')}
    output=run(tmp_path/'demo')
    with (ROOT/'examples/mini_retail/events.csv').open() as f:
        raw=list(csv.reader(f))[1:]
    quality=json.loads((output/'data_quality.json').read_text())
    assert quality['raw_events']==len(raw)
    assert quality['clean_events']==len({tuple(row) for row in raw})
    assert quality['future_property_joins']==0
    assert all(sha256(p)==digest for p,digest in published.items())
    first={p.name:sha256(p) for p in output.glob('*.json')}
    run(output)
    assert all(sha256(output/name)==digest for name,digest in first.items())
    assert (output/'ab/lab_clean.json').exists() and (output/'review.html').exists()
    assert 'SYNTHETIC' in (output/'alternative_coverage.md').read_text()
    assert 'Исходные свойства происходят из [Retailrocket]' not in (output/'alternative_coverage.md').read_text()
    for report in output.glob('*.md'):
        for target in re.findall(r'\]\(([^)]+)\)',report.read_text()):
            if not target.startswith(('https://','http://','#')):
                assert (report.parent/target).is_file(),(report,target)
    # A stale/tampered report must fail; a green verifier is not just existence checks.
    path=output/'sensitivity.json'
    payload=json.loads(path.read_text())
    payload['grid'][0]['conversion']=.999
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError,match='rates reconcile'):
        verify(output)


def test_demo_cannot_overwrite_historical_reports():
    with pytest.raises(ValueError,match='separate demo directory'):
        run(ROOT/'reports')
