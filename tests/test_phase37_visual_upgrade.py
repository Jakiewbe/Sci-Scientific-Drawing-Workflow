import json, tempfile, unittest, shutil
from pathlib import Path
from zipfile import ZipFile
from sci_fig.asset_specs import asset_to_ir
from sci_fig.modeling import compile_spec
from sci_fig.backends.render_vector2d import _RadialGradient, _editorial_geometry
from sci_fig.backends.physics_plots import render_svg_band_alignment
from sci_fig.flow_specs import load_flow_spec,flow_to_ir
from sci_fig.ir.validator import validate_ir_v1

ROOT=Path(__file__).resolve().parents[1]
class Phase37VisualUpgrade(unittest.TestCase):
 def test_native_gradient_and_six_primitives_zero_bitmap(self):
  t=ROOT/'build'/'phase37_test_tmp'
  shutil.rmtree(t, ignore_errors=True)
  t.mkdir(parents=True)
  try:
   p=t/'s.yaml'
   kinds=['lipid_bilayer_2d','lnp_cutaway_2d','dna_helix_2d','polymer_network_2d','band_block_2d','ribbon_arrow']
   items=[{'kind':k,'x':.02,'y':i*.15+.02,'w':.96,'h':.13} for i,k in enumerate(kinds)]
   items[5].update(x1=.1,y1=.3,x2=.9,y2=.7,color='#047857',end_color='#60B5CB',bend=0.0,width_mm=.8)
   items[2].update(r_loop_range=[.2,.7],cut_site=.6)
   items[4].update(layers=[{'name':'A','cb':-3,'vb':-5,'color':'#5CA7C2'}])
   ir=asset_to_ir({'model':'schematic_scene','style':'flat','items':items},p)
   out=Path(t)/'out';r=compile_spec(ir,out,'final')
   svg=(out/'figure_editable.svg').read_text()
   self.assertIn('<radialGradient',svg);self.assertNotIn('<image',svg)
   with ZipFile(out/'figure_editable.pptx') as z:
    data=b''.join(z.read(n) for n in z.namelist() if n.startswith('ppt/slides/'))
   self.assertNotIn(b'<a:blip',data);self.assertIn(b'path="circle"',data)
  finally:
   shutil.rmtree(t, ignore_errors=True)
 def test_voronoi_paths_are_connected(self):
  for n in range(3,13):
   for style in ('fast','slow'):
    parts,texts,lines=_editorial_geometry({'kind':'voronoi_mosaic','path_style':style,'grains':[{'label':f'G{i}'} for i in range(n)]},(0,0,40,40))
    self.assertTrue(lines and all(i==0 or lines[i][0:2]==lines[i-1][2:4] for i in range(len(lines))))
 def test_journal_flow_ir_and_shadow_flag(self):
  p=next((ROOT/'examples/disciplines_v3').glob('01*/flow.yaml'))
  ir=flow_to_ir(load_flow_spec(p),p)
  self.assertEqual(ir['visual_direction']['lookdev']['preset'],'journal_studio')
  self.assertTrue(any(g.get('lighting',{}).get('ground_shadow') for g in ir['scene_groups']))
 def test_documented_counts(self):
  self.assertEqual(len(__import__('sci_fig.asset_specs',fromlist=['SCHEMATIC_ITEM_KINDS']).SCHEMATIC_ITEM_KINDS),42)
if __name__=='__main__':
 unittest.main()
