"""Run the five CLI checks per example. Preserve diagnostics and timing even on a WARN."""
from pathlib import Path
from time import perf_counter
from PIL import Image
import json, subprocess, sys

root=Path(__file__).resolve().parent
logdir=root.parents[1]/'build'/'journal_refs'
logdir.mkdir(parents=True,exist_ok=True)
exe=Path(sys.executable).with_name('scidrawing.exe' if sys.platform=='win32' else 'scidrawing')
failed=False
for case in sys.argv[1:] or ['01_2d','02_25d','03_3d']:
    folder=root/case
    project=folder/'figure.project'
    timings={}
    def run(name,*args):
        start=perf_counter()
        proc=subprocess.run([exe,*args],capture_output=True,encoding='utf8',errors='replace')
        elapsed=round(perf_counter()-start,2)
        timings[name]=dict(seconds=elapsed,exit_code=proc.returncode,command=[str(a) for a in args])
        (logdir/f'{case}-{name}.log').write_text(proc.stdout+'\n'+proc.stderr,encoding='utf8')
        (logdir/f'{case}-times.json').write_text(json.dumps(timings,indent=2),encoding='utf8')
        print(case,name,elapsed,proc.returncode,flush=True)
        if proc.returncode:
            print((proc.stdout+proc.stderr)[-900:])
        return proc.returncode==0
    if not run('build','flow','build',folder/'flow.yaml','--out',project,'--quality','final'):
        failed=True
        continue
    ok=run('audit','audit',project,'--journal','nature_double','--strict','--out',project/'audit.json')
    for f in ['figure_editable.pptx','figure_300dpi.png','figure_editable.svg']:
        ext=f.split('.')[-1]
        ok=run(ext,'review',project/f,'--journal','nature_double','--out',project/f'review_{ext}.json') and ok
    failed |= not ok
    with Image.open(project/'figure_300dpi.png') as im:
        im.thumbnail((1600,1600),Image.Resampling.LANCZOS)
        im.convert('RGB').save(folder/'preview.jpg',quality=95,subsampling=0)
sys.exit(int(failed))
