"""Rebuild and inspect all delivery files. Reference images are used only by compare()."""
from pathlib import Path
from time import perf_counter
import subprocess
import sys
import json
import shutil
from PIL import Image,ImageDraw,ImageFont

root = Path(__file__).resolve().parent
qa = root.parents[1]/'build'/'journal_refs'
qa.mkdir(parents=True,exist_ok=True)
exe = Path(sys.executable).with_name('scidrawing.exe' if sys.platform=='win32' else 'scidrawing')
refs = {item['case'][:2]:item for item in json.loads((root/'sources40.json').read_text(encoding='utf8'))}


def compare(folder, n):
    source = refs[n]
    ref = qa/(source['pmcid']+'.jpg')
    if not ref.exists():
        print(f'No local reference {ref.name}. Comparison omitted.')
        return
    if source['doi'] not in (folder/'flow.yaml').read_text(encoding='utf8'):
        raise ValueError('Source DOI does not match the schematic')
    left = Image.open(ref).convert('RGB')
    right = Image.open(folder/'preview.jpg').convert('RGB')
    w = 864
    h = max(round(w*im.height/im.width) for im in (left,right))
    board = Image.new('RGB',(1800,h+119),'white')
    draw = ImageDraw.Draw(board)
    for i,im in enumerate((left,right)):
        x = 24+888*i
        height = round(w*im.height/im.width)
        board.paste(im.resize((w,height),Image.Resampling.LANCZOS),(x,58+(h-height)//2))
        heading = ('Original  /  Fig. 1  /  CC BY 4.0','SciDrawing  /  Schematic reproduction')[i]
        draw.text((x,13),heading,font=ImageFont.load_default(size=25),fill='#192E43')
    draw.line((900,10,900,h+62),fill='#BDC9D2',width=2)
    draw.line((24,h+69,1776,h+69),fill='#BDC9D2',width=2)
    credit = (f"{source['first_author']} et al.  |  {source['journal']} ({source['year']})  |  "
              f"doi.org/{source['doi']}  |  {source['license']}  |  Left resized, right redrawn")
    draw.text((24,h+82),credit,font=ImageFont.load_default(size=20),fill='#405267')
    dest = qa/f'compare_{n}.jpg'
    board.save(dest,quality=95,subsampling=0)
    if 'comparison' in source:
        gallery = root.parents[1]/'assets/gallery/journal_benchmarks'
        gallery.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(dest,gallery/source['comparison'])


def run(n):
    folder = root/refs[n]['case']
    project = folder/'figure.project'
    records = {}
    def cli(name,*args):
        start=perf_counter()
        process=subprocess.run([exe,*args],capture_output=True,encoding='utf8',errors='replace')
        records[name]=dict(seconds=round(perf_counter()-start,2),exit_code=process.returncode,
                           args=[str(v) for v in args])
        (qa/f'{n}-{name}.log').write_text(process.stdout+'\n'+process.stderr,encoding='utf8')
        (qa/f'{n}-times.json').write_text(json.dumps(records,indent=2),encoding='utf8')
        print(n,name,records[name]['seconds'],process.returncode,flush=True)
        if process.returncode and name in ('build','export','export300'):
            raise RuntimeError((process.stderr or process.stdout)[-1300:])
    cli('build','flow','build',folder/'flow.yaml','--out',project,'--quality','final','--debug-grid')
    with Image.open(project/'figure_300dpi.png') as im:
        im.thumbnail((1600,1600),Image.Resampling.LANCZOS)
        im.convert('RGB').save(folder/'preview.jpg',quality=96,subsampling=0)
    compare(folder,n)
    if n == '07':
        cli('export300','export',project,'--formats','pdf,png','--dpi','300','--out-dir',project/'exports300')
        if (project/'exports300/figure_300dpi.png').read_bytes() != (project/'figure_300dpi.png').read_bytes():
            raise RuntimeError('PNG from export differs from the build')
    cli('export','export',project,'--formats','tiff','--dpi','600')
    # Preserve the CLI's .tif and manifest in exports/ and supply the requested .tiff name.
    shutil.copyfile(project/'exports'/'figure_600dpi.tif',project/'figure_600dpi.tiff')
    cli('audit','audit',project,'--journal','nature_double','--strict','--out',project/'audit.json')
    for filename in ['figure_editable.pptx','figure_editable.svg','figure_300dpi.png','figure.pdf','figure_600dpi.tiff','']:
        kind = filename.split('.')[-1] or 'project'
        cli(kind,'review',project/filename,'--journal','nature_double','--out',project/f'review_{kind}.json')
    return not any(r['exit_code'] for r in records.values())


if __name__=='__main__':
    sys.exit(int(not all([run(n) for n in sys.argv[1:] or refs])))
