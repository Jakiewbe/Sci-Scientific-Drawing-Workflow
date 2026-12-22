"""Synthetic HAADF-like lattices, simulated diffraction and pseudocolor. No image inputs."""
import sys
from pathlib import Path
import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from drawing import Plate,INK,MUTED

p = Plate(__file__,159,'10.1038/s41467-023-37115-6')
rng = np.random.default_rng(37115)
white,cyan,orange = '#FFFFFF','#63DCED','#FF9A59'
stops = ['#091732','#235986','#39B1A5','#FBE981']


def texture(w,h,angle,edge,flip=False):
    y,x=np.mgrid[:h,:w].astype('f')
    noise=gaussian_filter(rng.normal(size=(h,w)).astype('f'),9)*.54
    boundary=w*edge + 8*np.sin(y/140)+.042*(y-h/2)
    side=(x-boundary)*(-1 if flip else 1)
    def lattice(a,period):
        u=(x*np.cos(a)-y*np.sin(a)+3*noise+1.25*np.sin(y/160))/period
        v=(x*np.sin(a)+y*np.cos(a)+.75*np.sin(x/90))/period
        main=np.exp(-((u-u.round())**2+(v-v.round())**2)*43)
        weak=np.exp(-((u%1-.5)**2+(v%1-.5)**2)*53)
        return main*(.82+.15*np.cos(np.pi*v)*np.exp(-(side/210)**2))+.34*weak
    a=lattice(angle,25)
    b=lattice(angle+.48,18)
    signal=np.where(side<0,a,.32*b)*(.96-.68*np.exp(-(side/25)**2))
    signal+=.09+.04*np.cos(x/93+y/163)+noise+rng.normal(0,.045,(h,w))
    return np.clip(gaussian_filter(signal,.76),0,1)


def save(name,array):
    Image.fromarray((np.clip(array,0,1)*255).astype('uint8')).convert('RGB').save(p.folder/(name+'.png'))


def panel(name,rect,**kw):
    p.layer(name,rect,dict(model='image',image_file=name+'.png',source_kind='microscope',source=p.title,
                          evidence_type='schematic',fit='cover',**kw),10 if kw else 0)


main=texture(1600,950,.038,.76)
save('bulk',main)
save('left',texture(640,1560,.24,.37,True))
save('right',texture(640,1560,-.13,.56))
panel('bulk',(5,11,88,52.25))
panel('left',(96,73,39,78))
panel('right',(138,73,39,78))
# Identical synthetic field, different color mapping. Its crop is exactly the selected square.
rgb=np.array([list(bytes.fromhex(s[1:])) for s in stops])/255
save('detail',np.stack([np.interp(main,np.linspace(0,1,len(rgb)),rgb[:,i]) for i in range(3)],axis=-1))
uv=[.46,.22,.80,.22+544/950]
panel('detail',(103,16,39,39),clip='circle',crop_uv=uv,border_color=INK,border_width_pt=.9)
p.mark('zoom_connector','cone',from_box=dict(ref='bulk',uv=uv),to_ref='detail',color='#60BACB',
       box_color=cyan,width_pt=.82,dashed=True)
p.mark('box','bulk_roi',pos=dict(ref='bulk',at=[.085,.22]),w=26,h=29.92,color=orange,width_pt=1.1)
for i,(key,title,x) in enumerate([('bulk','Faceted boundary',5),('left','General GB I',96),('right','General GB II',138)]):
    p.text('panel'+str(i),x+1.5,5.7 if not i else 68,'afg'[i],12,INK,True)
    p.text('title'+str(i),x+7,5.8 if not i else 68,title,9,INK,True,align='left')
    p.mark('scale_bar','scale'+str(i),pos=dict(ref=key,at=[.10,.91]),length_mm=9,label='2 nm',
           font_size_pt=7.5,bar_height_mm=.7,color=white)
    p.text('axis'+str(i),x+(79 if not i else 31),17 if not i else 79,'[135]' if i!=1 else '[100]',8,white,True)
p.mark('elbow_callout','gb',target=dict(ref='bulk',at=[.75,.14]),end=[53,15.0],side='left',
       text='(010) GB',color=white,width_pt=.85,dot=True,font_size_pt=8,bold=True)
# Fourier views and SAED sketches share indexed spot locations, not experimental intensities.
for j in range(4):
    Y,X=np.mgrid[-320:320,-320:320]
    r=np.hypot(X,Y)
    field=.037+.26*np.exp(-r/185)+rng.normal(0,.028,(640,640))
    for u in range(-1,2):
        for v in range(-2,3):
            dx=X-186*u
            dy=Y-92*v
            amp=1.0 if v%2==0 else (.49 if j%2 else .045)
            sig=10 if j<2 else 17
            field+=amp*(np.exp(-(dx**2+dy**2)/(2*sig**2))+.29*np.exp(-(dx**2+dy**2)/(13*sig**2)))
            if j<2:
                field+=amp*.45*np.exp(-abs(dx)/4-abs(dy)/64)+amp*.45*np.exp(-abs(dy)/4-abs(dx)/64)
    if j>=2:
        field[(r<35)|((Y>0)&(abs(X)<6))]=.008
    name='diff'+str(j)
    save(name,field)
    x,y=5+45*(j%2),66+43*(j//2)
    panel(name,(x,y,42,42))
    p.text('panel_diff'+str(j),x+3.1,y+3.2,'bcde'[j],11,white,True)
    p.text('mode'+str(j),x+38.8,y+3.2,('FFT' if j<2 else 'SAED'),8,white,True,align='right')
    for k in [-1,1]:
        for u in [-1,0,1]:
            if j%2 or (j>=2 and u):
                p.ring(f'spot_{j}_{k+1}_{u+1}',x+21+12.2*u,y+21+6*k,1.67,cyan if j%2 else orange)
p.mark('colorbar','intensity',pos=[154,22],w_mm=4,h_mm=29,stops=stops,
       ticks=[dict(value=v,label=s) for v,s in [(0,'0'),(.5,'0.5'),(1,'1')]],title='Intensity',unit='a.u.',font_size_pt=7.5)
p.text('note',91.5,155,'Schematic reproduction   •   Simulated HAADF, FFT and diffraction patterns. Scale bars are illustrative.',8,MUTED)
p.save()
