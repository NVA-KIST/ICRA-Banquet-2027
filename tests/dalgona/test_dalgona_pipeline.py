import sys,unittest,tempfile
from pathlib import Path
import numpy as np
import trimesh
from PIL import Image
from scipy.spatial.distance import pdist
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from dalgona_pipeline.geometry import half_thickness,fit_closed,profile_parameters,radial_outline
from dalgona_pipeline.photos import prepare_photo

DIM={'outer_diameter_mm':75,'flat_diameter_mm':68,'center_thickness_mm':6,'rim_thickness_mm':2}
class GeometryTests(unittest.TestCase):
    def test_profile_units_bounds_monotonic(self):
        r=np.linspace(0,1,1000);z=half_thickness(r,DIM)
        self.assertTrue(np.all(np.diff(z)<=1e-12))
        np.testing.assert_allclose(z[r<=68/75],.003)
        self.assertAlmostEqual(z[-1],.001)
        with self.assertRaises(ValueError):profile_parameters({'outer_diameter_mm':None})
    def test_closed_symmetry_and_diameter(self):
        m,info=fit_closed(DIM,np.ones(64),angular_samples=64,radial_samples=16)
        self.assertTrue(m.is_watertight);self.assertTrue(m.is_winding_consistent)
        n=info['top_vertex_count'];np.testing.assert_allclose(m.vertices[:n,:2],m.vertices[n:2*n,:2])
        np.testing.assert_allclose(m.vertices[:n,2],-m.vertices[n:2*n,2])
        self.assertAlmostEqual(pdist(m.vertices[-64:,:2]).max(),.075)
    def test_side_wall_split_at_mid_ring(self):
        m,info=fit_closed(DIM,np.ones(64),angular_samples=64,radial_samples=16)
        n=info['top_vertex_count'];F=m.faces
        side=F[(F>=2*n).any(1)]  # faces touching the z=0 mid ring
        self.assertEqual(len(side),4*64)
        z=m.vertices[side][:,:,2]
        # every side triangle lies entirely on one side of z=0 -> one photo per band, no alternation
        self.assertTrue(np.all((z>=-1e-12).all(1)|(z<=1e-12).all(1)))
    def test_photo_outline_changes_result(self):
        a,_=fit_closed(DIM,np.ones(64),angular_samples=64,radial_samples=16)
        theta=np.arange(64)*2*np.pi/64;r=1-.1*np.exp(-((theta-2)/.4)**2)
        b,_=fit_closed(DIM,r,angular_samples=64,radial_samples=16)
        self.assertGreater(np.max(np.abs(a.vertices[:,:2]-b.vertices[:,:2])),.001)
    def test_photo_border_and_hole_rejected(self):
        import cv2
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);rgb=np.zeros((200,200,3),np.uint8);rgb[:]=[150,100,30];Image.fromarray(rgb).save(p/'a.png')
            settings={'hsv_lower':[0,0,0],'hsv_upper':[179,255,255],'texture_size':64}
            with self.assertRaises(ValueError):prepare_photo(p/'a.png',settings)
            mask=np.zeros((200,200),np.uint8);cv2.circle(mask,(100,100),70,255,-1);cv2.circle(mask,(100,100),20,0,-1);cv2.imwrite(str(p/'mask.png'),mask)
            with self.assertRaises(ValueError):prepare_photo(p/'a.png',settings,p/'mask.png')
if __name__=='__main__':unittest.main()
