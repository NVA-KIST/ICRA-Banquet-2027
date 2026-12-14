"""Shared monitor face geometry and selective in-place updates of adopted assets."""
import hashlib
import json
import math
from pathlib import Path


def expression_paths(state, center, style):
    """Return curves in the monitor's front-facing X/Z plane."""
    cx,cy,cz=center
    def xyz(points):return [(cx+x,cy,cz+z) for x,z in points]
    paths=[]
    radius=style.get('stroke_radius_m',.003)
    def add(name,points,color='pink',closed=False,r=radius):
        paths.append(dict(name=name,points=xyz(points),color=color,closed=closed,radius=r))
    if state=='WORKING':
        # Supplied reference: round eyes, right-looking pupils, asymmetric smile.
        for side,sign in [('Left',-1),('Right',1)]:
            x=sign*.052
            add('Eye_'+side,[(x+.025*math.cos(t),.030+.028*math.sin(t)) for t in [i*2*math.pi/48 for i in range(48)]],'cyan',True)
            add('Pupil_'+side,[(x+.008+.004*math.cos(t),.035+.004*math.sin(t)) for t in [i*2*math.pi/24 for i in range(24)]],'cyan',True,r=.005)
        control=[(-.065,-.063),(-.012,-.079),(.049,-.045),(.075,.006)]
        points=[]
        for i in range(49):
            t=i/48;u=1-t
            points.append(tuple(u**3*control[0][k]+3*u*u*t*control[1][k]+3*u*t*t*control[2][k]+t**3*control[3][k] for k in [0,1]))
        add('Mouth',points,'cyan')
        add('Mouth_Corner',[(.065,.004),(.075,.009),(.081,.002)],'cyan')
    elif state=='FAIL':
        gap=style['fail_eye_center_x_m'];half=style['fail_eye_half_width_m']
        height=style['fail_eye_height_m'];slope=style['fail_eye_half_rise_m']
        left=[(-gap-half,height+slope),(-gap+half,height-slope)]
        add('Eye_Left',left);add('Eye_Right',[(-x,z) for x,z in reversed(left)])
        add('Mouth',[(.052*math.cos(t),-.045+.035*math.sin(t)) for t in [i*math.pi/29 for i in range(30)]])
    elif state=='E-STOP':
        gap=style['cry_eye_center_x_m'];eye_z=style['cry_eye_height_m']
        for side,sign in [('Left',-1),('Right',1)]:
            x=sign*gap
            add('Eye_'+side,[(x+.025*math.cos(t),eye_z-.010*math.sin(t)) for t in [i*math.pi/23 for i in range(24)]])
            add('Brow_'+side,[(x-sign*.022,eye_z+.032),(x+sign*.022,eye_z+.020)])
            add('Tear_Stream_'+side,[(x,eye_z-.011),(x,-.019)],'cyan',r=style['tear_stroke_radius_m'])
            add('Tear_'+side,[(x,-.019),(x-.010,-.039),(x-.007,-.048),(x,-.052),(x+.007,-.048),(x+.010,-.039)],'cyan',True,r=style['tear_stroke_radius_m'])
        add('Mouth',[(.037*math.cos(t),-.080+.018*math.sin(t)) for t in [i*math.pi/29 for i in range(30)]])
    else:
        for side,sign in [('Left',-1),('Right',1)]:
            add('Eye_'+side,[(sign*.055+.025*math.cos(t),.022*math.sin(t)) for t in [i*math.pi/19 for i in range(20)]],'cyan')
        add('Mouth',[(.052*math.cos(t),-.045-.035*math.sin(t)) for t in [i*math.pi/29 for i in range(30)]],'cyan')
    return paths


def update_assets(config,root):
    """Change only expression objects; preserve robot motion, cameras and textures."""
    import bpy
    import numpy as np
    from pxr import Usd,UsdGeom,UsdShade,Gf,Vt
    from build_d405 import save
    from banquet_design import Design
    d=config['design']['monitors'];style=d['expression_style'];reports=[]
    def signature(o):
        data={'matrix':list(map(list,o.matrix_basis)),'parent':o.parent.name if o.parent else None,'type':o.type}
        if o.type=='MESH':data['vertices']=[list(v.co) for v in o.data.vertices]
        if o.animation_data and o.animation_data.action:data['action']=o.animation_data.action.name
        return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
    for target in d['expression_targets']:
        blend=root/target['blend'];bpy.ops.wm.open_mainfile(filepath=str(blend));scene=bpy.context.scene
        mappings=target['states'];prefixes=tuple(k+'Emoji_' for k in mappings)
        preserved={o.name:signature(o) for o in scene.objects if not o.name.startswith(prefixes)}
        made=[]
        for prefix,state in mappings.items():
            old=[o for o in scene.objects if o.name.startswith(prefix+'Emoji_')]
            assert old,(blend,prefix)
            pink=next(o.data.materials[0] for o in old if 'Eye' in o.name)
            cyan=next((o.data.materials[0] for o in old if 'Tear' in o.name),None)
            if cyan is None:cyan=pink
            collection=old[0].users_collection[0];parent=old[0].parent
            body=scene.objects[prefix+'Monitor_Body'];x,y,z=body.matrix_world.translation
            center=(x-d['width_m']/2+d['width_m']*d['status_fraction']/2,y-.030,z+.045)
            paths=expression_paths(state,center,style)
            if state=='FAIL':
                left=np.array(paths[0]['points']);right=np.array(paths[1]['points'])[::-1]
                assert np.allclose(left[:,2],right[:,2]) and np.allclose(left[:,0]+right[:,0],2*center[0])
            for o in old:bpy.data.objects.remove(o,do_unlink=True)
            builder=Design.__new__(Design)
            for path in paths:
                o=builder.line(prefix+'Emoji_'+path['name'],path['points'],path['radius'],cyan if path['color']=='cyan' else pink,collection,path['closed'])
                # Newly authored points are in scene-world coordinates.
                if parent:
                    o.parent=parent;o.matrix_parent_inverse=parent.matrix_world.inverted()
                made.append(o)
        assert all(signature(scene.objects[n])==s for n,s in preserved.items())
        save(blend)
        graph=bpy.context.evaluated_depsgraph_get()
        for usd_rel in target['usd']:
            path=root/usd_rel
            if not path.exists():continue
            stage=Usd.Stage.Open(str(path))
            for prefix,state in mappings.items():
                old=[p for p in stage.Traverse() if p.GetName().startswith(prefix+'Emoji_') and not p.GetParent().GetName().startswith(prefix+'Emoji_')]
                assert old,(path,prefix)
                parent=old[0].GetParent();parent_path=parent.GetPath();materials={}
                for p in old:
                    for child in Usd.PrimRange(p):
                        if child.IsA(UsdGeom.Mesh):
                            material,_=UsdShade.MaterialBindingAPI(child).ComputeBoundMaterial()
                            materials['cyan' if 'Tear' in p.GetName() else 'pink']=material
                for p in old:stage.RemovePrim(p.GetPath())
                parent_world=np.array(UsdGeom.XformCache().GetLocalToWorldTransform(parent)).T
                for obj in [o for o in made if o.name.startswith(prefix+'Emoji_')]:
                    evaluated=obj.evaluated_get(graph);mesh=evaluated.to_mesh()
                    prim=UsdGeom.Xform.Define(stage,parent_path.AppendChild(obj.name))
                    local=np.linalg.inv(parent_world)@np.array(obj.matrix_world)
                    prim.AddTransformOp().Set(Gf.Matrix4d(local.T.tolist()))
                    geom=UsdGeom.Mesh.Define(stage,prim.GetPath().AppendChild('Geometry'))
                    geom.CreatePointsAttr(Vt.Vec3fArray([Gf.Vec3f(*v.co) for v in mesh.vertices]))
                    geom.CreateFaceVertexCountsAttr([len(p.vertices) for p in mesh.polygons]);geom.CreateFaceVertexIndicesAttr([v for p in mesh.polygons for v in p.vertices])
                    geom.CreateSubdivisionSchemeAttr('none');geom.CreateNormalsAttr(Vt.Vec3fArray([Gf.Vec3f(*v.normal) for v in mesh.vertices]));geom.SetNormalsInterpolation('vertex')
                    material=materials['cyan' if 'Tear' in obj.name else 'pink']
                    UsdShade.MaterialBindingAPI.Apply(geom.GetPrim()).Bind(material)
                    evaluated.to_mesh_clear()
            stage.GetRootLayer().Save()
        reports.append({'blend':target['blend'],'states':mappings,'unchanged_other_objects':len(preserved),'updated_usd':target['usd']})
    output=root/config['output_dir']/'expression_update.json';output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps({'passed':True,'updates':reports},indent=2)+'\n')
    print('MONITOR_EXPRESSIONS_UPDATED',json.dumps(reports),flush=True)


def update_working_state(config, root):
    """Add a timeline-driven working expression without changing terminal faces."""
    import csv
    import bpy
    from pxr import Usd, UsdGeom, UsdShade, Gf, Vt, Tf
    from banquet_design import Design
    d = config['design']['monitors']; working = d['working_expression']
    blend = root / config['asset_dir'] / 'banquet.blend'
    usd = root / config['usd_dir'] / 'banquet.usdc'
    bpy.ops.wm.open_mainfile(filepath=str(blend)); scene = bpy.context.scene
    scene.frame_set(config['display_frame']); bpy.context.view_layer.update()
    stage = Usd.Stage.Open(str(usd))
    builder = Design.__new__(Design)
    cyan = next(o.data.materials[0] for o in scene.objects if o.name.startswith('R01_Emoji_Eye'))
    material = None
    for p in stage.Traverse():
        if p.IsA(UsdGeom.Mesh) and str(p.GetPath()).startswith('/World/R01_Emoji_Eye'):
            material, _ = UsdShade.MaterialBindingAPI(p).ComputeBoundMaterial(); break
    assert material
    report = {}
    for station in config['stations']:
        sid = station['id']; prefix = sid + '_Working_'
        rows = list(csv.DictReader((root / working['trajectory_dir'] / sid / 'trajectory.csv').open()))
        frames = [int(row['frame']) for row in rows if row['phase'] in working['phases']]
        start, end = min(frames), max(frames)
        assert frames == list(range(start, end + 1))
        events = [(1,False),(start,True),(end,True),(end+1,False)]
        for obj in list(scene.objects):
            if obj.name.startswith(prefix): bpy.data.objects.remove(obj,do_unlink=True)
        for prim in list(stage.GetPrimAtPath('/World').GetChildren()):
            if prim.GetName().startswith(prefix): stage.RemovePrim(prim.GetPath())
        body = scene.objects[sid+'_Monitor_Body']; x,y,z = body.matrix_world.translation
        center = (x-d['width_m']/2+d['width_m']*d['status_fraction']/2,y-.030,z+.045)
        collection = body.users_collection[0]; made = []
        for path in expression_paths('WORKING',center,d['expression_style']):
            made.append(builder.line(prefix+'Emoji_'+path['name'],path['points'],path['radius'],cyan,collection,path['closed']))
        for suffix,content in [('Status','WORKING'),('Snapshot_Label','SNAPSHOT')]:
            original = scene.objects[sid+'_'+suffix]
            obj = original.copy();obj.data=original.data.copy();obj.animation_data_clear();obj.name=prefix+suffix
            collection.objects.link(obj);obj.data.body=content
            if suffix=='Status':obj.data.materials.clear();obj.data.materials.append(cyan)
            made.append(obj)
        originals = [o for o in scene.objects if o.name.startswith(sid+'_Emoji_') or o.name in [sid+'_Status',sid+'_Snapshot_Label']]
        bpy.context.view_layer.update();graph=bpy.context.evaluated_depsgraph_get()
        for obj in made:
            ev=obj.evaluated_get(graph);mesh=ev.to_mesh()
            prim=UsdGeom.Xform.Define(stage,'/World/'+obj.name)
            prim.AddTransformOp().Set(Gf.Matrix4d([list(row) for row in obj.matrix_world.transposed()]))
            geom=UsdGeom.Mesh.Define(stage,prim.GetPath().AppendChild('Geometry'))
            geom.CreatePointsAttr(Vt.Vec3fArray([Gf.Vec3f(*v.co) for v in mesh.vertices]))
            geom.CreateFaceVertexCountsAttr([len(p.vertices) for p in mesh.polygons])
            geom.CreateFaceVertexIndicesAttr([v for p in mesh.polygons for v in p.vertices])
            geom.CreateSubdivisionSchemeAttr('none')
            UsdShade.MaterialBindingAPI.Apply(geom.GetPrim()).Bind(material)
            ev.to_mesh_clear()
        for obj in originals+made:
            is_working=obj in made
            for frame,active in events:
                obj.hide_render=obj.hide_viewport=not (active if is_working else not active)
                obj.keyframe_insert(data_path='hide_render',frame=frame)
                obj.keyframe_insert(data_path='hide_viewport',frame=frame)
            prim=stage.GetPrimAtPath('/World/'+Tf.MakeValidIdentifier(obj.name));assert prim,obj.name
            visibility=UsdGeom.Imageable(prim).CreateVisibilityAttr()
            visibility.Set('invisible' if is_working else 'inherited')
            for frame,active in events:
                visibility.Set('inherited' if (active if is_working else not active) else 'invisible',frame)
        report[sid]={'working_frames':[start,end],'end_state':d['states'][len(report)]}
    scene.frame_set(config['display_frame']);bpy.context.view_layer.update()
    bpy.context.preferences.filepaths.save_version=0
    stage.GetRootLayer().Save();bpy.ops.wm.save_as_mainfile(filepath=str(blend))
    (root/config['output_dir']/'working_expression_update.json').write_text(json.dumps({'timeline_only':True,'reference':working['reference'],'stations':report},indent=2)+'\n')
    print('WORKING_EXPRESSION_UPDATED',json.dumps(report),flush=True)
