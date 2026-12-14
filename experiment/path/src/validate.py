"""Independent checks for projection/depth conventions and saved experiment artifacts."""
import json
from pathlib import Path
import numpy as np
import cv2
from geometry import ROOT, curve_distance, experiment_root


def main(config_path,read_only=False):
    cfg=json.loads(Path(config_path).read_text());exp=experiment_root(config_path);data=exp/'data'/cfg['sample'];out=exp/'output'/cfg['sample']
    cal=json.loads((out/'calibration.json').read_text());K=np.array(cal['K']);f=K[0,0];B=cal['baseline_m']
    # Exact geometric identity: test recovered depth without invoking the stereo matcher.
    z=np.array([.14,.147,.15,.16]);d=f*B/z
    assert np.allclose(f*B/d,z,rtol=0,atol=1e-12)
    # Directed point-to-segment distances must not depend on curve sampling density.
    assert np.allclose(curve_distance(np.array([[.3,.2],[1.2,0]]),np.array([[0.,0],[1.,0]])),[.2,.2])
    images={n:cv2.imread(str(out/(n+'.png'))) for n in ['left','right']}
    w,h=cal['image_size'];assert all(im.shape==(h,w,3) for im in images.values())
    saturated={name:float(np.mean(np.all(im==255,axis=2))) for name,im in images.items()}
    assert max(saturated.values())<.01, 'Images are overexposed'
    for name in ['left','right']:
        depth=np.load(out/(name+'_depth_gt_m.npy'));disp=np.load(out/(name+'_disparity_gt_px.npy'));mask=np.isfinite(depth)
        assert mask.sum()>10000 and np.all(depth[mask]>0)
        assert np.allclose(disp[mask]*depth[mask],f*B,rtol=1e-6)
        assert cal['cameras'][name]['projection_max_error_px']<.001
    left=np.load(out/'left_centerline_gt_px.npy');right=np.load(out/'right_centerline_gt_px.npy')
    assert np.max(abs(left[:,1]-right[:,1]))<1e-9, 'Epipolar rows disagree'
    assert np.all(left[:,0]-right[:,0]>0), 'Disparity sign is reversed'
    geometry=json.loads((data/'geometry_validation.json').read_text());assert geometry['closed_edges'] and geometry['signed_volume_mm3']>0
    assert abs(geometry['maximum_groove_depth_mm']-cfg['groove_depth_mm'])<.01
    metrics=json.loads((out/'metrics.json').read_text());assert metrics['parameters']==cfg
    valid=np.load(out/'stereo_valid.npy');estimated=np.load(out/'depth_est_m.npy')
    assert np.all(np.isfinite(estimated[valid])) and np.all(np.isnan(estimated[~valid]))
    truth=np.load(out/'left_depth_gt_m.npy');region=np.load(out/'stereo_visible_gt.npy')&valid
    mae=float(np.mean(np.abs(estimated[region]-truth[region]))*1000)
    assert abs(mae-metrics['depth']['candy']['error']['mae_mm'])<1e-5
    result={'checks_passed':['closed_positive_volume_mesh','configured_physical_groove_depth','image_dimensions','no_major_saturation','projection_matches_blender','optical_Z_disparity_identity','epipolar_alignment_and_sign','distance_metric_known_case','invalid_depth_is_NaN','saved_metrics_recomputed','config_matches_outputs'],'saturated_white_fraction':saturated,'blender_projection_max_error_px':max(c['projection_max_error_px'] for c in cal['cameras'].values()),'physical_camera_accuracy_claimed':False}
    if not read_only:(out/'validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config',type=Path)
    parser.add_argument('--read-only',action='store_true')
    args=parser.parse_args();main(args.config,args.read_only)
