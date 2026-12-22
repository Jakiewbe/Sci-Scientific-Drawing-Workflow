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
refs = {'04':'PMC10079928','05':'PMC10587095','06':'PMC10502113','07':'PMC9357016'}


def compare(folder, n):
    ref = qa/(refs[n]+'.jpg')
    if not ref.exists():
        print(f'No local reference {ref.name}. Comparison omitted.')
        return
    left = Image.open(ref).convert('RGB')
    right = Image.open(folder/'preview.jpg').convert('RGB')
    w = 1260
    h = max(round(w*im.height/im.width) for im in (left,right))
    board = Image.new('RGB',(2*w+96,h+134),'white')
    draw = ImageDraw.Draw(board)
    font = ImageFont.load_default(size=28)
    for i,im in enumerate((left,right)):
        x = 32+i*(w+32)
        height=round(w*im.height/im.width)
        board.paste(im.resize((w,height),Image.Resampling.LANCZOS),(x,74+(h-height)//2))
        draw.text((x,21),'AB'[i],font=font,fill='#1D3042')
    draw.line((w+48,15,w+48,h+75),fill='#BDC9D2',width=2)
    credit = (folder/'flow.yaml').read_text(encoding='utf8').split('DOI ')[1].split(' ')[0]
    draw.text((32,h+91),f'Fig. 1    /    {credit}    /    CC BY 4.0    /    Layout study {n}    /    Synthetic data and illustrations',font=font,fill='#405267')
    board.save(qa/f'compare_{n}.jpg',quality=94,subsampling=0)


def run(n):
    folder = next(root.glob(n+'_*'))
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
