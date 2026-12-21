#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d)
echo "$work"
cp -R harbor/transfer "$work/"
mkdir "$work/transfer/tests/transit_seek"
cp transit_seek/{__init__,solo,agents,game,clues,timetable,routing}.py "$work/transfer/tests/transit_seek/"
for agent in oracle nop; do
  harbor run -p "$work/transfer" -a "$agent" --jobs-dir "$work/jobs" --job-name "$agent"
  python3 - "$work/jobs/$agent" "$agent" <<'PY'
import json,sys,pathlib
p=pathlib.Path(sys.argv[1])
trial,=p.glob('*/result.json')
d=json.loads(trial.read_text())
assert not d.get('exception_info'), d.get('exception_info')
reward=d['verifier_result']['rewards']['reward']
assert reward==int(sys.argv[2]=='oracle'),reward
print(sys.argv[2],reward)
PY
done
