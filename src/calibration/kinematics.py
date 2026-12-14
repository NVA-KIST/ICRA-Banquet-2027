"""M1013 serial-chain FK/IK; metres, radians, column-vector transforms."""
import numpy as np


def fk(q, origins, base, tool=None):
    t=np.array(base,dtype=float).copy();positions=[];axes=[]
    for origin,angle in zip(origins,q):
        t=t@origin;positions.append(t[:3,3].copy());axes.append(t[:3,2].copy())
        c,s=np.cos(angle),np.sin(angle)
        t=t@np.array([[c,-s,0,0],[s,c,0,0],[0,0,1,0],[0,0,0,1]])
    if tool is not None:t=t@tool
    j=np.stack([np.r_[np.cross(a,t[:3,3]-p),a] for p,a in zip(positions,axes)],axis=1)
    return t,j


def solve(target, seed, origins, base, tool, orientation=None):
    q=np.array(seed,dtype=float).copy()
    if orientation is None:orientation=fk(q,origins,base,tool)[0][:3,:3]
    weights=np.diag([1,1,1,.2,.2,.2]);lower=np.array([-2*np.pi,-2*np.pi,-2.7925,-2*np.pi,-2*np.pi,-2*np.pi])
    for _ in range(160):
        t,j=fk(q,origins,base,tool)
        er=.5*sum((np.cross(t[:3,i],orientation[:,i]) for i in range(3)),np.zeros(3))
        ep=np.array(target)-t[:3,3]
        if np.linalg.norm(ep)<1e-7 and np.linalg.norm(er)<1e-6:return q
        a=weights@j;e=weights@np.r_[ep,er]
        dq=a.T@np.linalg.solve(a@a.T+np.eye(6)*1e-8,e)
        q=np.clip(q+np.clip(dq,-.06,.06),lower,-lower)
    raise ValueError(f'IK did not converge: position {np.linalg.norm(ep):.6g} m, orientation {np.linalg.norm(er):.6g}')


def interpolate_waypoints(points, speed, fps):
    points=np.asarray(points,dtype=float);result=[points[0]]
    for a,b in zip(points[:-1],points[1:]):
        count=max(2,int(np.ceil(np.linalg.norm(b-a)/speed*fps)))
        result.extend(a+(b-a)*t for t in np.linspace(0,1,count+1)[1:])
    return np.asarray(result)
