"""Stage orchestration for pure image estimation and robot verification."""
import json,time,hashlib
from pathlib import Path
import cv2,numpy as np
from .workspace import fit,require_current,assess_view,CalibrationError
from .validation import verify,guard_checks,overlay


def read(path):return json.loads(path.read_text())
def write(path,data):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(data,indent=2)+'\n')
def digest(data):return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def run(stage,C,root,config_path,args):
    asset=root/C['asset_dir'];out=root/C['output_dir'];image_path=out/'measurements/global.png'
    intrinsics=read(asset/'intrinsics.json')[C['global_camera']]
    image=cv2.imread(str(image_path));calib_path=out/'workspace_calibration.json'
    if stage=='calibrate':
        manifest=read(out/'capture_manifest.json');entry=next(f for f in manifest['frames'] if f['name']=='global')
        try:
            if not 0<=time.time()-entry['timestamp_unix_s']<=C['quality']['max_calibration_age_s']:raise CalibrationError('Capture is old; run capture again')
            result=fit(image,C,intrinsics)
        except Exception:
            write(calib_path,{'valid':False,'reason':'latest fit failed'})
            write(asset/'calibration/workspace.json',{'valid':False,'reason':'latest fit failed'});raise
        result.update(created_unix_s=entry['timestamp_unix_s'],source_image_sha256=hashlib.sha256(image_path.read_bytes()).hexdigest(),camera=C['global_camera'])
        result['config_sha256']=digest(C);result['intrinsics_sha256']=digest(intrinsics)
        write(calib_path,result);cv2.imwrite(str(out/'calibrated.jpg'),overlay(image,result,C))
        print('CALIBRATED',result['reprojection_rmse_px'],'px')
    elif stage=='verify':
        write(out/'verification.json',{'passed':False,'reason':'verification not completed'})
        write(asset/'calibration/workspace.json',{'valid':False,'reason':'verification not completed'})
        calibration=read(calib_path);require_current(calibration,C,intrinsics['resolution'])
        if hashlib.sha256(image_path.read_bytes()).hexdigest()!=calibration['source_image_sha256']:raise CalibrationError('Image does not match calibration')
        frames=read(asset/'registered_frames.json');result=verify(image,calibration,C,frames['verification_plane_height_m'])
        result['calibration_sha256']=digest(calibration)
        result['view_check']=assess_view(image,calibration,C)
        result['guard_checks']=guard_checks(image,calibration,C,intrinsics)
        shifted=cv2.imread(str(out/'measurements/global_shifted.png'))
        if shifted is None:raise CalibrationError('Camera-shift test capture is missing')
        try:assess_view(shifted,calibration,C)
        except CalibrationError as e:result['camera_shift_rejected']={'passed':True,'reason':str(e)}
        else:raise CalibrationError('Changed camera view was accepted')
        refit=fit(shifted,C,intrinsics)
        result['camera_shift_recalibration']=verify(shifted,refit,C,frames['verification_plane_height_m'])
        result['passed']=result['passed'] and result['camera_shift_recalibration']['passed']
        cv2.imwrite(str(out/'recalibrated.jpg'),overlay(shifted,refit,C,result['camera_shift_recalibration']))
        # Simulator truth is loaded only after image-based estimation and independent checks.
        truth=read(out/'evaluation_truth.json')['cameras'][C['global_camera']]
        estimate=np.asarray(calibration['T_camera_board']);actual=np.asarray(truth['T_camera_board'])
        result['evaluation_only_camera_translation_error_m']=float(np.linalg.norm(np.linalg.inv(estimate)[:3,3]-np.linalg.inv(actual)[:3,3]))
        relative=estimate[:3,:3]@actual[:3,:3].T
        result['evaluation_only_camera_rotation_error_deg']=float(np.degrees(np.arccos(np.clip((np.trace(relative)-1)/2,-1,1))))
        write(out/'verification.json',result);cv2.imwrite(str(out/'verified.jpg'),overlay(image,calibration,C,result))
        if not result['passed']:
            write(asset/'calibration/workspace.json',{'valid':False,'reason':'independent verification failed'})
            raise CalibrationError('Independent accuracy gate failed')
        write(asset/'calibration/workspace.json',calibration)
        print('VERIFIED',result['rmse_xy_m']*1000,'mm RMS',result['max_xy_m']*1000,'mm max')
    elif stage=='air-draw':
        from .activities import air_draw
        air_draw(C,root,config_path,args)
