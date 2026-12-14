"""Held-out image targets and explicit invalid-input checks."""
import cv2,numpy as np
from .markers import detect
from .workspace import fit,pixel_to_plane,require_current,CalibrationError


def marker_center(quad):
    h=cv2.getPerspectiveTransform(np.array([[0,0],[1,0],[1,1],[0,1]],np.float32),np.array(quad,np.float32))
    p=h@np.array([.5,.5,1.]);return p[:2]/p[2]


def verify(image,calibration,config,height):
    found=detect(image,config['dictionary']);rows=[]
    for mid,xy in config['verification_centers_board_m'].items():
        if int(mid) not in found:raise CalibrationError('Missing independent verification marker '+mid)
        center=marker_center(found[int(mid)])
        point=pixel_to_plane([center],calibration,height)[0]
        error=float(np.linalg.norm(point[:2]-xy))
        rows.append({'id':int(mid),'image_center_px':center.tolist(),'estimated_board_m':point.tolist(),'registered_board_xy_m':xy,'xy_error_m':error})
    errors=np.array([r['xy_error_m'] for r in rows]);rmse=float(np.sqrt(np.mean(errors**2)));maximum=float(errors.max())
    passed=rmse<=config['quality']['verification_rmse_m'] and maximum<=config['quality']['verification_max_m']
    return {'passed':passed,'independent_marker_ids':[r['id'] for r in rows],'rmse_xy_m':rmse,'max_xy_m':maximum,'points':rows,'scope':'held-out image targets at registered raised plane; not marker-fit residual'}


def guard_checks(image,calibration,config,intrinsics):
    found=detect(image,config['dictionary']);first=config['quality']['required_marker_ids'][0]
    obscured=image.copy();cv2.fillConvexPoly(obscured,np.rint(found[first]).astype(np.int32),(127,127,127))
    cases=[('missing_marker',lambda:fit(obscured,config,intrinsics)),
           ('wrong_resolution',lambda:fit(image[::2,::2],config,intrinsics)),
           ('expired_calibration',lambda:require_current(calibration,config,intrinsics['resolution'],calibration['created_unix_s']+config['quality']['max_calibration_age_s']+1))]
    result=[]
    for name,fn in cases:
        try:fn()
        except CalibrationError as e:result.append({'case':name,'rejected':True,'reason':str(e)})
        else:raise AssertionError('Invalid input was accepted: '+name)
    return result


def overlay(image,calibration,config,verification=None):
    out=image.copy();found=detect(image,config['dictionary'])
    for mid,q in found.items():
        color=(0,200,0) if mid in config['quality']['required_marker_ids'] else (0,220,255)
        cv2.polylines(out,[np.rint(q).astype(np.int32)],True,color,2)
        xy=np.rint(q[0]).astype(int);cv2.putText(out,str(mid),tuple(xy),cv2.FONT_HERSHEY_SIMPLEX,.65,color,2)
    lines=[f"R01 WORKSPACE: {len(calibration['marker_ids'])}/4 markers",f"Fit reprojection RMS: {calibration['reprojection_rmse_px']:.3f} px"]
    if verification:lines +=[f"Independent XY RMS: {verification['rmse_xy_m']*1000:.3f} mm",f"Independent max: {verification['max_xy_m']*1000:.3f} mm",'PASS' if verification['passed'] else 'FAIL']
    cv2.rectangle(out,(12,12),(720,48+36*len(lines)),(20,20,20),-1)
    for i,line in enumerate(lines):cv2.putText(out,line,(28,46+i*36),cv2.FONT_HERSHEY_SIMPLEX,.85,(235,235,235),2)
    return out
