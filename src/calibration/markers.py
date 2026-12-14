"""ArUco artwork and image detection. No simulator world transforms are read here."""
import cv2
import numpy as np


def dictionary(name):
    if not hasattr(cv2.aruco,name):raise ValueError('Unknown ArUco dictionary '+name)
    return cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco,name))


def artwork(config, directory):
    directory.mkdir(parents=True,exist_ok=True)
    ids=set(map(int,config['marker_centers_board_m']))|set(map(int,config['verification_centers_board_m']))
    for mid in sorted(ids):
        code=cv2.aruco.generateImageMarker(dictionary(config['dictionary']),mid,480)
        canvas=cv2.copyMakeBorder(code,60,60,60,60,cv2.BORDER_CONSTANT,value=255)
        assert cv2.imwrite(str(directory/f'aruco_{mid}.png'),canvas)


def detect(image, name):
    if image is None or image.ndim not in (2,3):raise ValueError('Missing camera image')
    gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY) if image.ndim==3 else image
    params=cv2.aruco.DetectorParameters();params.cornerRefinementMethod=cv2.aruco.CORNER_REFINE_APRILTAG
    detector=cv2.aruco.ArucoDetector(dictionary(name),params)
    result={}
    # AprilTag quad fitting is accurate for oblique borders, but can miss a small
    # valid quad; supplement missing IDs with the adaptive-threshold detector.
    for method in (cv2.aruco.CORNER_REFINE_APRILTAG,cv2.aruco.CORNER_REFINE_SUBPIX):
        params.cornerRefinementMethod=method;detector=cv2.aruco.ArucoDetector(dictionary(name),params)
        corners,ids,_=detector.detectMarkers(gray)
        if ids is None:continue
        if len(set(ids.flatten()))!=len(ids):raise ValueError('Duplicate marker IDs in camera view')
        for mid,quad in zip(ids.flatten(),corners):
            quad=np.asarray(quad,dtype=float).reshape(4,2);mid=int(mid)
            if mid in result and np.linalg.norm(quad.mean(0)-result[mid].mean(0))>5:
                raise ValueError('Conflicting detections for marker '+str(mid))
            result.setdefault(mid,quad)
    return result


def corners(center, size, height=0):
    x,y=center;r=size/2
    return np.array([[x-r,y+r,height],[x+r,y+r,height],[x+r,y-r,height],[x-r,y-r,height]],dtype=float)
