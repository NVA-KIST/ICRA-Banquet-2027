"""Configurable, provisional F/T–RG2–needle stack using the vendor's USD geometry.

Joint frames/mimic signs are read from the vendor asset; poses are kinematic only.
This module does not claim a fabricated adapter, force sensor, or validated grasp.
"""
import math
import tempfile
from pathlib import Path
import bpy
from mathutils import Matrix, Vector
from pxr import Gf, Sdf, Usd, UsdGeom


def posed_rg2(source, grip_width):
    stage = Usd.Stage.Open(str(source))
    joints = [p for p in stage.GetPrimAtPath('/onrobot_rg2/Physics').GetChildren()
              if p.GetTypeName().startswith('Physics')]
    def joint_frame(j, i):
        p = j.GetAttribute(f'physics:localPos{i}').Get()
        q = j.GetAttribute(f'physics:localRot{i}').Get()
        m = Gf.Matrix4d(1).SetRotate(Gf.Quatd(q.GetReal(), Gf.Vec3d(q.GetImaginary())))
        m.SetTranslateOnly(Gf.Vec3d(p))
        return m
    def pose(angle):
        world = {'/onrobot_rg2': Gf.Matrix4d(1)}
        for j in joints:
            a = str(j.GetRelationship('physics:body0').GetTargets()[0])
            b = str(j.GetRelationship('physics:body1').GetTargets()[0])
            q = 0
            if j.GetTypeName() == 'PhysicsRevoluteJoint':
                gear = next((v.Get() for v in j.GetAttributes() if 'gearing' in v.GetName()), None)
                q = angle if gear is None else -angle * gear
            axis = j.GetAttribute('physics:axis').Get() or 'Z'
            v = {'X': Gf.Vec3d(1,0,0), 'Y': Gf.Vec3d(0,1,0), 'Z': Gf.Vec3d(0,0,1)}[axis]
            world[b] = joint_frame(j,1).GetInverse() * Gf.Matrix4d().SetRotate(Gf.Rotation(v,q)) * joint_frame(j,0) * world[a]
            UsdGeom.Xformable(stage.GetPrimAtPath(b)).MakeMatrixXform().Set(world[b])
        bc = UsdGeom.BBoxCache(0, ['default','render'])
        bounds = [bc.ComputeWorldBound(stage.GetPrimAtPath('/onrobot_rg2/Geometry/'+s+'_finger_tip_link')).ComputeAlignedRange() for s in ('left','right')]
        return bounds[1].GetMin()[0]-bounds[0].GetMax()[0], bounds, world
    lo, hi = 0., 70.
    for _ in range(28):
        angle = (lo+hi)/2
        gap, bounds, world = pose(angle)
        if gap < grip_width: lo = angle
        else: hi = angle
    gap, bounds, world = pose((lo+hi)/2)
    center = ((bounds[1].GetMin()[0]+bounds[0].GetMax()[0])/2,
              (bounds[1].GetMin()[1]+bounds[1].GetMax()[1])/2,
              (bounds[1].GetMin()[2]+bounds[1].GetMax()[2])/2)
    # Author the reviewed joint pose as a purely visual USD for Blender import.
    # Keep original vendor physics USD intact alongside the library source.
    flat = Usd.Stage.Open(stage.Flatten())
    flat.RemovePrim('/onrobot_rg2/Physics')
    for p in flat.Traverse():
        schemas=[a for a in p.GetAppliedSchemas() if not a.startswith(('Physics','Physx','Newton'))]
        p.SetMetadata('apiSchemas', Sdf.TokenListOp.CreateExplicit(schemas))
    return flat, {'driver_angle_deg':(lo+hi)/2, 'jaw_gap_m':gap,
                  'grip_center_vendor_m':list(center), 'pose_kind':'kinematic closed pose, no force/grasp simulation'}


def replace_stack(scene, scenes, prefix, C, ROOT, helpers):
    box, cylinder, material, place = (helpers[k] for k in ('box','cylinder','material','place'))
    tool = scene.objects[prefix+'_Tool_Root']
    def descendants(o):
        return {o} | {d for c in o.children for d in descendants(c)}
    keep = {tool}
    for name in (prefix+'_05_Camera_Mount', prefix+'_tool_mount'):
        if scene.objects.get(name): keep |= descendants(scene.objects[name])
    for o in list(descendants(tool)-keep):
        bpy.data.objects.remove(o, do_unlink=True)
    old = bpy.data.collections.get(prefix+'_D405_ANGLED_MOUNT')
    if old:bpy.data.collections.remove(old)
    col = bpy.data.collections.new(prefix+'_RG2_STACK')
    for s in scenes:s.collection.children.link(col)
    tool.animation_data_clear()
    tool['stack_status'] = 'PROVISIONAL: flange / F-T / adapter / RG2 / captive needle holder'
    tool['tcp_recheck_required_after_regrip'] = True
    dark = material(prefix+' sensor housing', (.035,.045,.055), .65)
    metal = material(prefix+' adapter aluminum', (.45,.48,.50), .8)
    blue = material(prefix+' sensor band', (.025,.12,.23), .45)
    steel = material(prefix+' needle steel', (.58,.62,.65), .85, .25)
    components = []
    def mass(o, value, kind='assumed'):
        o['mass_kg'] = value;o['mass_status'] = kind
        components.append((o,value))
    def disk(name,z,r,h,mat,m):
        o=cylinder(prefix+'_'+name,Matrix.Translation((0,0,z)),r,h,col,tool,mat)
        o['interface_status']='provisional dimensions; Doosan CAD pending';mass(o,m);return o
    disk('Flange_Adapter_PROVISIONAL',-.003,.040,.006,metal,.081)
    disk('FT_Sensor_PROVISIONAL',-.022,.040,.032,dark,.28)
    disk('FT_Identification_Band',-.022,.0402,.006,blue,.005)
    disk('RG2_Adapter_PROVISIONAL',-.044,.040,.012,metal,.12)
    flat, grip = posed_rg2(ROOT/C['gripper_asset'], C['grip_holder_width_m'])
    with tempfile.TemporaryDirectory(prefix='rg2_pose_') as temp:
        path=Path(temp)/'rg2_pose.usdc';flat.GetRootLayer().Export(str(path))
        before=set(bpy.data.objects)
        bpy.ops.wm.usd_import(filepath=str(path), import_cameras=False, import_lights=False)
        imported=set(bpy.data.objects)-before
    roots=[o for o in imported if o.parent not in imported]
    assert len(roots)==1, [o.name for o in roots]
    rg=roots[0]
    for o in imported:
        for c in list(o.users_collection):c.objects.unlink(o)
        col.objects.link(o)
        o.name=prefix+'_RG2_'+o.name
    rg.parent=tool;rg.matrix_parent_inverse=Matrix()
    gc=Vector(grip['grip_center_vendor_m'])
    rg.matrix_basis=Matrix.Translation((gc.x,-gc.y,C['rg2_mount_z_m']))@Matrix.Rotation(math.pi,4,'Y')
    rg['source']=C['gripper_asset'];rg['driver_angle_deg']=grip['driver_angle_deg']
    rg['pose_kind']=grip['pose_kind']
    # Mass of the actual vendor asset is retained for review; accessories are estimates.
    rg['mass_kg']=.7168110955390148;rg['mass_status']='vendor USD total, not measured assembled tool'
    # Use each link's vendor center of mass at the posed transform, not the root origin.
    vendor=Usd.Stage.Open(str(ROOT/C['gripper_asset']))
    wc=UsdGeom.XformCache()
    total=0.;weighted=Vector()
    for p in flat.GetPrimAtPath('/onrobot_rg2/Geometry').GetChildren():
        original=vendor.GetPrimAtPath(p.GetPath())
        m=original.GetAttribute('physics:mass').Get()
        com=original.GetAttribute('physics:centerOfMass').Get()
        if m and com is not None:
            pos=wc.GetLocalToWorldTransform(p).Transform(Gf.Vec3d(com))
            weighted+=Vector(pos)*m;total+=m
    assert abs(total-.7168110955390148)<1e-5, total
    rg_com=rg.matrix_basis@(weighted/total)
    z=C['rg2_mount_z_m']-gc.z
    holder=box(prefix+'_Needle_Holder',Matrix.Translation((0,0,z)),(C['grip_holder_width_m'],.016,.034),col,tool,metal,.0005)
    holder['description']='Flat parallel grip faces; axial shoulder and captive collet; engineering concept'
    mass(holder,.018)
    # Shoulder limits insertion depth; collet retains the thin needle independently of RG2 pressure.
    shoulder=box(prefix+'_Holder_Axial_Stop',Matrix.Translation((0,0,z-.019)),(.022,.020,.004),col,tool,dark)
    mass(shoulder,.006)
    collet=cylinder(prefix+'_Replaceable_Collet',Matrix.Translation((0,0,z-.027)),.0045,.012,col,tool,steel);mass(collet,.005)
    tip=C['aim_point_tool_m'][2]
    shaft_top=z-.033;tip_base=tip+.005
    shaft=cylinder(prefix+'_Needle_Shaft',Matrix.Translation((0,0,(shaft_top+tip_base)/2)),.00075,shaft_top-tip_base,col,tool,steel,24);mass(shaft,.001)
    bpy.ops.mesh.primitive_cone_add(vertices=24,radius1=0,radius2=.00075,depth=.005)
    needle=place(bpy.context.object,prefix+'_Needle_Tip',col,tool,steel,Matrix.Translation((0,0,tip+.0025)));mass(needle,.0001)
    for name,loc in [('needle_tip_actual',(0,0,tip)),('needle_tip_rest',(0,0,tip)),('FT_frame',(0,0,-.038)),('RG2_mount',(0,0,C['rg2_mount_z_m']))]:
        o=bpy.data.objects.new(prefix+'_'+name,None);col.objects.link(o);o.parent=tool;o.location=loc;o.empty_display_size=.008
        o['frame_units']='meters, tool frame at flange; needle toward -Z'
    # Rigid collar on the gripper housing. It avoids modifying the official mesh.
    for sign in (-1,1):
        plate=box(prefix+f'_Camera_Clamp_Face_{sign}',Matrix.Translation((0,sign*.025,C['arm_z_m'])),(.084,.008,.018),col,tool,metal)
        mass(plate,.025)
        side=box(prefix+f'_Camera_Clamp_Side_{sign}',Matrix.Translation((sign*.038,.0,C['arm_z_m'])),(.008,.042,.018),col,tool,metal)
        mass(side,.016)
    bpy.context.view_layer.update()
    grip.update(holder_center_tool_m=[0,0,z], tcp_tool_m=C['aim_point_tool_m'], gripper_com_tool_m=list(rg_com),gripper_mass_kg=total,
                provisional_components=[{'object':o.name,'mass_kg':m,'com_tool_m':list(o.matrix_basis.translation)} for o,m in components])
    return grip


def audit_camera_gripper(scene,prefix):
    """Triangle intersections plus vertex-to-surface clearance; attachment collar excluded."""
    from mathutils.bvhtree import BVHTree
    deps=bpy.context.evaluated_depsgraph_get()
    camera=[o for o in scene.objects if o.type=='MESH' and (o.name.startswith('D405_') or any(c.name==prefix+'_D405_ANGLED_MOUNT' for c in o.users_collection))]
    gripper=[o for o in scene.objects if o.type=='MESH' and o.name.startswith(prefix+'_RG2_')]
    def mesh(o):
        e=o.evaluated_get(deps);m=e.to_mesh();verts=[e.matrix_world@v.co for v in m.vertices];polys=[tuple(p.vertices) for p in m.polygons];e.to_mesh_clear()
        return verts,BVHTree.FromPolygons(verts,polys)
    targets=[(o,*mesh(o)) for o in gripper];worst=(1.,None,None);overlaps=[]
    for a in camera:
        av,at=mesh(a)
        for b,bv,bt in targets:
            if at.overlap(bt):overlaps.append([a.name,b.name])
            for points,tree in [(av,bt),(bv,at)]:
                for p in points:
                    hit=tree.find_nearest(p,worst[0])
                    if hit[0] is not None and hit[3]<worst[0]:worst=(hit[3],a.name,b.name)
    assert not overlaps,overlaps
    assert worst[0]>.001,worst
    return {'triangle_intersections':overlaps,'sampled_surface_clearance_m':worst[0],'closest_pair':list(worst[1:]),'scope':'fixed closed RG2 pose versus D405 housing and bent bracket; collar contacts excluded'}


def payload_estimate(scene, prefix, stack, C):
    """Payload planning estimate, never a measured controller payload setting."""
    tool=scene.objects[prefix+'_Tool_Root'];inv=tool.matrix_world.inverted()
    parts=list(stack['provisional_components'])
    parts.append({'object':'RG2_vendor_asset','mass_kg':stack['gripper_mass_kg'],'com_tool_m':stack['gripper_com_tool_m']})
    camera=scene.objects['D405_Root']
    parts.append({'object':'D405_assumed','mass_kg':C['camera_mass_assumed_kg'],
                  'com_tool_m':list(inv@camera.matrix_world@Vector((0,0,C['body_depth_m']/2)))})
    deps=bpy.context.evaluated_depsgraph_get()
    for o in scene.objects:
        if o.type!='MESH' or not any(c.name==prefix+'_D405_ANGLED_MOUNT' for c in o.users_collection):continue
        e=o.evaluated_get(deps);m=e.to_mesh();m.calc_loop_triangles()
        volume=abs(sum(m.vertices[t.vertices[0]].co.dot(m.vertices[t.vertices[1]].co.cross(m.vertices[t.vertices[2]].co))/6 for t in m.loop_triangles))
        e.to_mesh_clear()
        steel=any(k in o.name for k in ('M3','Washer'))
        mass=volume*(7850 if steel else 2700)
        parts.append({'object':o.name,'mass_kg':mass,'com_tool_m':list(inv@o.matrix_world.translation)})
    mass=sum(p['mass_kg'] for p in parts)
    com=sum((Vector(p['com_tool_m'])*p['mass_kg'] for p in parts),Vector())/mass
    tool['payload_estimate_kg']=mass;tool['payload_com_estimate_tool_m']=list(com)
    tool['payload_status']='ESTIMATE ONLY: assumed F/T, adapters, camera; no cables. Measure before controller use.'
    flange=scene.objects.get('M1013_link_6')
    mount=flange.matrix_world.inverted()@tool.matrix_world if flange else Matrix()
    tip=scene.objects[prefix+'_needle_tip_actual']
    tcp=mount@inv@tip.matrix_world
    return {'mass_kg':mass,'com_tool_m':list(com),'components':parts,
            'flange_to_tool_matrix':list(map(list,mount)), 'flange_to_tcp_matrix':list(map(list,tcp)),
            'status':tool['payload_status'], 'tcp_status':'nominal geometry only; recheck after every regrip'}
