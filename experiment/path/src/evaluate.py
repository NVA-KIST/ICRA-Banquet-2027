"""Stereo-only reconstruction, depth-derived path extraction, then independent GT evaluation."""
import json
from pathlib import Path
import cv2
import numpy as np
from geometry import ROOT, curve_distance, experiment_root


def thin(mask):
    skeleton=(mask>0).astype('uint8')
    for _ in range(200):
        changed=False
        for phase in (0,1):
            a=np.pad(skeleton,1)
            p=[a[:-2,1:-1],a[:-2,2:],a[1:-1,2:],a[2:,2:],a[2:,1:-1],a[2:,:-2],a[1:-1,:-2],a[:-2,:-2]]
            neighbors=sum(p);transitions=sum(((p[i]==0)&(p[(i+1)%8]==1)).astype('uint8') for i in range(8))
            gate=(p[0]*p[2]*p[4]==0)&(p[2]*p[4]*p[6]==0) if phase==0 else (p[0]*p[2]*p[6]==0)&(p[0]*p[4]*p[6]==0)
            remove=(skeleton==1)&(neighbors>=2)&(neighbors<=6)&(transitions==1)&gate
            changed|=bool(remove.any());skeleton[remove]=0
        if not changed:break
    return skeleton


def sample_curve(points,spacing):
    cumulative=np.r_[0,np.cumsum(np.linalg.norm(np.diff(points,axis=0),axis=1))]
    d=np.linspace(0,cumulative[-1],max(2,int(np.ceil(cumulative[-1]/spacing))+1))
    return np.column_stack([np.interp(d,cumulative,points[:,i]) for i in range(points.shape[1])])


def reconstruct(left,right,cfg,cal):
    p=cfg['matcher'];block=p['block_size']
    kwargs=dict(numDisparities=p['num_disparities'],blockSize=block,P1=8*block*block,P2=32*block*block,
                disp12MaxDiff=1,preFilterCap=31,uniquenessRatio=p['uniqueness_ratio'],speckleWindowSize=p['speckle_window_size'],speckleRange=p['speckle_range'],mode=cv2.STEREO_SGBM_MODE_SGBM_3WAY)
    l=cv2.cvtColor(left,cv2.COLOR_BGR2GRAY);r=cv2.cvtColor(right,cv2.COLOR_BGR2GRAY)
    disparity=cv2.StereoSGBM_create(minDisparity=p['min_disparity'],**kwargs).compute(l,r).astype('float32')/16
    right_min=-p['min_disparity']-p['num_disparities']+1
    dr=cv2.StereoSGBM_create(minDisparity=right_min,**kwargs).compute(r,l).astype('float32')/16
    yy,xx=np.indices(disparity.shape,dtype='float32');xr=xx-disparity
    right_sample=cv2.remap(dr,xr,yy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT,borderValue=right_min-1)
    valid=(disparity>=p['min_disparity'])&(right_sample>=right_min)&(xr>=0)&(xr<left.shape[1]-1)&(np.abs(disparity+right_sample)<=p['lr_tolerance_px'])
    depth=np.full(disparity.shape,np.nan,dtype='float32');depth[valid]=cal['K'][0][0]*cal['baseline_m']/disparity[valid]
    return disparity,depth,valid


def extract(depth,valid,cfg,cal):
    """No GT maps, groove mask or GT centerline accepted by this function."""
    K=np.array(cal['K']);f=K[0,0];C=np.array(cal['cameras']['left']['center_world_m'])
    yy,xx=np.indices(depth.shape);x=(xx-K[0,2])*depth/f+C[0];y=-(yy-K[1,2])*depth/f+C[1]
    weights=cv2.GaussianBlur(valid.astype('float32'),(0,0),.8)
    smoothed=cv2.GaussianBlur(np.nan_to_num(depth,nan=0),(0,0),.8)/np.maximum(weights,1e-8)
    depression=(smoothed-(C[2]-cfg['center_thickness_mm']/2000))*1000
    settings=cfg['extraction'];roi=(x*x+y*y<(settings['roi_radius_mm']/1000)**2)&valid&(weights>.95)
    mask=((depression>settings['minimum_depth_mm'])&roi).astype('uint8')*255
    mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
    n,labels,stats,_=cv2.connectedComponentsWithStats(mask)
    for i in range(1,n):
        if stats[i,cv2.CC_STAT_AREA]<settings['minimum_component_pixels']:mask[labels==i]=0
    skeleton=thin(mask)
    contours,hierarchy=cv2.findContours(skeleton*255,cv2.RETR_CCOMP,cv2.CHAIN_APPROX_NONE)
    loops=[c for i,c in enumerate(contours) if hierarchy[0,i,3]>=0 and cv2.contourArea(c)>1000] if hierarchy is not None else []
    if not loops:return mask,skeleton,None,None,{'status':'no_closed_loop','components':n-1,'reason':'Depth threshold does not produce a substantial closed loop; no forced completion.'}
    pixels=max(loops,key=cv2.contourArea)[:,0,:].astype(float)
    pixels=sum(np.roll(pixels,k,axis=0) for k in range(-2,3))/5
    pixels=np.vstack([pixels,pixels[0]])
    pixels=sample_curve(pixels,settings['spacing_mm']/1000*f/(C[2]-.003))
    z=cv2.remap(smoothed,pixels[:,0].astype('float32').reshape(1,-1),pixels[:,1].astype('float32').reshape(1,-1),cv2.INTER_LINEAR).ravel()
    points=np.column_stack([(pixels[:,0]-K[0,2])*z/f+C[0],-(pixels[:,1]-K[1,2])*z/f+C[1],C[2]-z])
    points=sample_curve(points,settings['spacing_mm']/1000)
    pixels=np.column_stack([(points[:,0]-C[0])*f/(C[2]-points[:,2])+K[0,2],-(points[:,1]-C[1])*f/(C[2]-points[:,2])+K[1,2]])
    return mask,skeleton,points,pixels,{'status':'closed_candidate','points':len(points),'components':n-1,'length_mm':float(np.linalg.norm(np.diff(points,axis=0),axis=1).sum()*1000)}


def errors(values):
    return {'count':int(len(values)),'mae_mm':float(np.mean(np.abs(values))*1000),'rmse_mm':float(np.sqrt(np.mean(values*values))*1000),'absolute_p95_mm':float(np.percentile(np.abs(values),95)*1000),'bias_mm':float(np.mean(values)*1000)} if len(values) else None


def color_map(values,valid,low,high):
    q=np.clip((np.nan_to_num(values,nan=low)-low)/(high-low),0,1)
    color=cv2.applyColorMap((q*255).astype('uint8'),cv2.COLORMAP_TURBO);color[~valid]=0
    return color


def profile_chart(out,gt,depth,cal):
    """A fixed image-row cross-section; no GT-guided path extraction."""
    from PIL import Image, ImageDraw, ImageFont

    row=520
    columns=np.arange(490,741)
    reference_depth=cal['cameras']['left']['center_world_m'][2]-.003
    truth=(gt[row,columns]-reference_depth)*1000
    estimate=(depth[row,columns]-reference_depth)*1000
    np.savetxt(out/'cross_section.csv',np.column_stack([columns,np.full(len(columns),row),truth,estimate]),delimiter=',',header='u_px,v_px,gt_depression_mm,stereo_depression_mm',comments='')
    canvas=Image.new('RGB',(1050,450),'white');d=ImageDraw.Draw(canvas)
    font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',16)
    d.text((65,15),'Depth cross-section at image row v=520 (positive = below flat top)',font=font,fill='black')
    x0,x1,y0,y1=80,1000,65,370
    for tick in [-.4,-.2,0,.2,.4,.6,.8,1.0]:
        y=y1-(tick+.4)/1.4*(y1-y0);d.line((x0,y,x1,y),fill='#dddddd');d.text((15,y-9),str(tick),font=font,fill='black')
    for tick in [500,550,600,650,700,740]:
        x=x0+(tick-columns[0])/(columns[-1]-columns[0])*(x1-x0);d.text((x-15,y1+8),str(tick),font=font,fill='black')
    d.text((470,410),'Image column u (px)',font=font,fill='black')
    for values,color in [(truth,'#0088aa'),(estimate,'#c74725')]:
        segment=[]
        for col,value in zip(columns,values):
            if not np.isfinite(value):
                if len(segment)>1:d.line(segment,fill=color,width=2)
                segment=[];continue
            segment.append((x0+(col-columns[0])/(columns[-1]-columns[0])*(x1-x0),y1-(np.clip(value,-.4,1)+.4)/1.4*(y1-y0)))
        if len(segment)>1:d.line(segment,fill=color,width=2)
    d.text((720,42),'GT',font=font,fill='#0088aa');d.text((800,42),'Stereo estimate',font=font,fill='#c74725')
    canvas.save(out/'cross_section.jpg',quality=95)


def main(config_path):
    from PIL import Image, ImageDraw

    cfg=json.loads(Path(config_path).read_text());exp=experiment_root(config_path);out=exp/'output'/cfg['sample'];data=exp/'data'/cfg['sample']
    cal=json.loads((out/'calibration.json').read_text());left=cv2.imread(str(out/'left.png'));right=cv2.imread(str(out/'right.png'))
    disparity,depth,valid=reconstruct(left,right,cfg,cal)
    np.save(out/'disparity_est_px.npy',disparity);np.save(out/'depth_est_m.npy',depth);np.save(out/'stereo_valid.npy',valid)
    mask,skeleton,path,pixels,status=extract(depth,valid,cfg,cal)
    cv2.imwrite(str(out/'groove_mask_est.png'),mask);cv2.imwrite(str(out/'centerline_est.png'),skeleton*255)
    if path is not None:
        np.save(out/'centerline_est_world_m.npy',path)
        (out/'trajectory_candidate.json').write_text(json.dumps({'frame':'candy_world','units':'meters','stage':'synthetic_depth_candidate_no_IK','points':path.tolist()},indent=2)+'\n')
    # Ground truth enters only here, after reconstruction and extraction.
    gt=np.load(out/'left_depth_gt_m.npy');gtr=np.load(out/'right_depth_gt_m.npy');gtcurve=np.load(data/'centerline_gt_world_m.npy')
    gtmask=np.isfinite(gt);yy,xx=np.indices(gt.shape,dtype='float32');f=cal['K'][0][0];B=cal['baseline_m'];C=np.array(cal['cameras']['left']['center_world_m'])
    gt_disp=f*B/gt;xr=xx-np.nan_to_num(gt_disp,nan=1e6)
    right_depth=cv2.remap(gtr,xr,yy,cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=float('nan'))
    visible=gtmask&np.isfinite(right_depth)&(np.abs(gt-right_depth)<.0001)
    world_xy=np.column_stack([((xx-cal['K'][0][2])*gt/f+C[0])[gtmask],(-(yy-cal['K'][1][2])*gt/f)[gtmask]])
    distance=np.full(gt.shape,np.inf);distance[gtmask]=curve_distance(world_xy,gtcurve[:,:2])
    groove=gtmask&(distance<cfg['groove_width_mm']/2000)
    np.save(out/'candy_mask_gt.npy',gtmask);np.save(out/'groove_mask_gt.npy',groove);np.save(out/'stereo_visible_gt.npy',visible)
    cv2.imwrite(str(out/'groove_mask_gt.png'),groove.astype('uint8')*255)
    evaluation={'opencv_version':cv2.__version__,'parameters':cfg,'depth':{},'path_extraction':status,'ground_truth_used_for_extraction':False}
    for name,region in [('candy',visible),('groove',visible&groove),('interior',visible&(distance>cfg['groove_width_mm']/2000))]:
        good=region&valid
        evaluation['depth'][name]={'available_pixels':int(region.sum()),'valid_fraction':float(good.sum()/max(1,region.sum())),'error':errors(depth[good]-gt[good])}
    evaluation['depth']['disparity_mae_px']=float(np.mean(np.abs(disparity[visible&valid]-gt_disp[visible&valid])))
    gtuv=np.load(out/'left_centerline_gt_px.npy');overlay=left.copy();cv2.polylines(overlay,[np.rint(gtuv).astype('int32')],True,(255,255,0),2)
    if path is not None:
        a=curve_distance(path[:,:2],gtcurve[:,:2])*1000;b=curve_distance(gtcurve[:,:2],path[:,:2])*1000
        a3=curve_distance(path,gtcurve)*1000;b3=curve_distance(gtcurve,path)*1000
        scores={}
        for tol in cfg['evaluation']['tolerances_mm']:
            precision=float(np.mean(a<=tol));recall=float(np.mean(b<=tol))
            scores[str(tol)]={'precision':precision,'recall':recall,'f1':2*precision*recall/max(precision+recall,1e-12)}
        evaluation['centerline']={'mean_symmetric_xy_mm':float((a.mean()+b.mean())/2),'hd95_xy_mm':float(max(np.percentile(a,95),np.percentile(b,95))),'hausdorff_xy_mm':float(max(a.max(),b.max())),'mean_symmetric_3d_mm':float((a3.mean()+b3.mean())/2),'f1_at_tolerance_mm':scores,'closed':bool(np.allclose(path[0],path[-1]))}
        cv2.polylines(overlay,[np.rint(pixels).astype('int32')],True,(0,255,0),1)
    else:evaluation['centerline']=None
    cv2.imwrite(str(out/'trajectory_overlay.jpg'),overlay)
    panels=[('LEFT',left),('RIGHT',right),('GT depth (145..151 mm)',color_map(gt*1000,gtmask,145,151)),('Stereo depth (145..151 mm)',color_map(depth*1000,valid&gtmask,145,151)),('Abs depth error (0..1 mm)',color_map(np.abs(depth-gt)*1000,valid&gtmask,0,1)),('Cyan: GT | Green: depth candidate',overlay)]
    sheet=Image.new('RGB',(1536,832),(25,25,25));draw=ImageDraw.Draw(sheet)
    for i,(title,im) in enumerate(panels):
        tile=Image.fromarray(cv2.cvtColor(im,cv2.COLOR_BGR2RGB));tile=tile.resize((512,384));x=i%3*512;y=i//3*416
        draw.text((x+10,y+8),title,fill='white');sheet.paste(tile,(x,y+32))
    sheet.save(out/'comparison.jpg',quality=95)
    profile_chart(out,gt,depth,cal)
    (out/'metrics.json').write_text(json.dumps(evaluation,indent=2,allow_nan=False)+'\n')
    print(json.dumps({k:v for k,v in evaluation.items() if k!='parameters'},indent=2),flush=True)


if __name__=='__main__':
    import sys
    main(sys.argv[1])
