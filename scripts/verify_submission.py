"""Offline acceptance of all final LLM trials. No credentials or network required."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from workbench.common import ROOT,read_json
from workbench.report import report,verify
folders=[ROOT/'evidence/ab-verified',*sorted((ROOT/'evidence/updates-verified').glob('*/trials'))]
results={str(p.relative_to(ROOT)):verify(p) for p in folders}
for path,result in results.items():print(path,json.dumps(result,ensure_ascii=False))
if len(folders)<2 or not all(r['valid'] for r in results.values()):raise SystemExit(1)
print('Verified independent trials:',sum(r['trials'] for r in results.values()))
