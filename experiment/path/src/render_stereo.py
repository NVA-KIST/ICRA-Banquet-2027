"""Blender: render parallel stereo and ray-cast exact optical-Z ground truth."""
import argparse
import json
import sys
from pathlib import Path
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
sys.path.insert(0,str(Path(__file__).resolve().parent))
from geometry import experiment_root

ROOT = Path(__file__).resolve().parents[1]


def main(config_path):
    cfg=json.loads(Path(config_path).read_text());exp=experiment_root(config_path);data=exp/'data'/cfg['sample'];out=exp/'output'/cfg['sample']
    out.mkdir(parents=True,exist_ok=True)
    geometry=np.load(data/'geometry.npz');vertices=geometry['vertices'];faces=geometry['faces'];ntop=int(geometry['top_face_count'])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mesh=bpy.data.meshes.new('Measured_scale_synthetic_groove');mesh.from_pydata(vertices.tolist(),[],faces.tolist());mesh.update()
    candy=bpy.data.objects.new('Umbrella_1_physical_groove',mesh);bpy.context.collection.objects.link(candy)
    material=bpy.data.materials.new('Photographic_front');material.use_nodes=True
    tex=material.node_tree.nodes.new('ShaderNodeTexImage');tex.image=bpy.data.images.load(str(data/'albedo_reference.png'));tex.image.pack()
    bsdf=material.node_tree.nodes.get('Principled BSDF');bsdf.inputs['Roughness'].default_value=.8
    material.node_tree.links.new(tex.outputs['Color'],bsdf.inputs['Base Color'])
    side=bpy.data.materials.new('Candy_back_and_sides');side.use_nodes=True
    side.node_tree.nodes.get('Principled BSDF').inputs['Base Color'].default_value=(.45,.26,.09,1)
    side.node_tree.nodes.get('Principled BSDF').inputs['Roughness'].default_value=.8
    mesh.materials.append(material);mesh.materials.append(side);uv=mesh.uv_layers.new(name='ReferenceXY')
    for polygon in mesh.polygons:
        polygon.material_index=0 if polygon.index<ntop else 1
        polygon.use_smooth=polygon.index<2*ntop
        for li in polygon.loop_indices:
            co=mesh.vertices[mesh.loops[li].vertex_index].co
            uv.data[li].uv=(co.x/cfg['texture_width_m']+.5,co.y/cfg['texture_width_m']+.5)
    candy['groove_depth_mm']=cfg['groove_depth_mm'];candy['groove_width_mm']=cfg['groove_width_mm']
    candy['ground_truth_note']='Synthetic designed geometry, not measured real candy.'
    scene=bpy.context.scene;scene.unit_settings.system='METRIC';scene.render.engine='CYCLES';scene.cycles.samples=cfg['render']['samples']
    scene.cycles.seed=cfg['seed'];scene.cycles.use_denoising=False
    scene.render.film_transparent=False
    world=bpy.data.worlds.new('Neutral_background');world.use_nodes=True;world.node_tree.nodes['Background'].inputs[0].default_value=(.08,.08,.08,1);world.node_tree.nodes['Background'].inputs[1].default_value=cfg['render']['world_strength'];scene.world=world
    bpy.ops.object.light_add(type='AREA',location=(-.04,-.03,.18));light=bpy.context.object;light.name='Softbox';light.data.energy=cfg['render']['area_light_energy_w'];light.data.shape='DISK';light.data.size=.12;light.rotation_euler=(-light.location).to_track_quat('-Z','Y').to_euler()
    camcfg=cfg['camera'];w,h=camcfg['width'],camcfg['height'];f=camcfg['fx_px'];B=camcfg['baseline_m'];height=camcfg['height_m']
    assert f==camcfg['fy_px']
    scene.render.resolution_x=w;scene.render.resolution_y=h;scene.render.resolution_percentage=100
    scene.render.pixel_aspect_x=scene.render.pixel_aspect_y=1
    scene.render.image_settings.file_format='PNG';scene.render.image_settings.color_mode='RGB';scene.render.image_settings.color_depth='8'
    scene.view_settings.view_transform='Standard';scene.view_settings.look='None'
    K=np.array([[f,0,(w-1)/2],[0,f,(h-1)/2],[0,0,1.]])
    calibration={'image_size':[w,h],'K':K.tolist(),'distortion':[0,0,0,0,0],'baseline_m':B,'R_right_from_left':np.eye(3).tolist(),'T_right_from_left_m':[-B,0,0],
                 'depth_convention':'Optical axis Z in meters, not Euclidean ray length; NaN outside candy.','pixel_convention':'Integer indices are pixel centers; cx=(width-1)/2, cy=(height-1)/2.','cameras':{},'limitations':cfg['limitations']}
    cams={}
    for name,x in [('left',-B/2),('right',B/2)]:
        cd=bpy.data.cameras.new(name);cam=bpy.data.objects.new(name,cd);scene.collection.objects.link(cam)
        cam.location=(x,0,height);cam.rotation_euler=(0,0,0);cd.type='PERSP';cd.sensor_fit='HORIZONTAL';cd.sensor_width=36;cd.lens=f*36/w;cd.clip_start=camcfg['clip_start_m'];cd.clip_end=camcfg['clip_end_m'];cams[name]=cam
        R=np.diag([1.,-1.,-1.]);C=np.array([x,0,height]);T=-R@C
        calibration['cameras'][name]={'R_world_to_camera':R.tolist(),'t_world_to_camera_m':T.tolist(),'center_world_m':C.tolist()}
    scene.camera=cams['left'];bpy.context.preferences.filepaths.save_version=0
    scene.render.filepath=str(out/'left.png')
    bpy.ops.object.select_all(action='DESELECT');candy.select_set(True);bpy.context.view_layer.objects.active=candy
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D':
                space=area.spaces.active;space.clip_start=.001;space.clip_end=10
                space.shading.type='MATERIAL';space.overlay.show_extras=False
                space.region_3d.view_location=Vector((0,0,0));space.region_3d.view_distance=.15
                space.region_3d.view_rotation=Vector((.7,-.8,1.2)).to_track_quat('Z','Y')
    bpy.ops.file.pack_all();bpy.ops.wm.save_as_mainfile(filepath=str(out/'stereo_scene.blend'))
    tree=BVHTree.FromPolygons(vertices.tolist(),faces.tolist(),all_triangles=True)
    gtcurve=np.load(data/'centerline_gt_world_m.npy')
    rays=0
    for name,cam in cams.items():
        scene.camera=cam;scene.render.filepath=str(out/(name+'.png'));bpy.ops.render.render(write_still=True)
        depth=np.full((h,w),np.nan,dtype='float32');origin=cam.location.copy()
        for v in range(h):
            for u in range(w):
                direction=Vector(((u-K[0,2])/f,-(v-K[1,2])/f,-1));direction.normalize()
                hit,normal,index,distance=tree.ray_cast(origin,direction,.5)
                if hit is not None:depth[v,u]=height-hit.z
            if v%128==0:print(name,'truth row',v,flush=True)
        np.save(out/(name+'_depth_gt_m.npy'),depth)
        np.save(out/(name+'_disparity_gt_px.npy'),f*B/depth)
        points=gtcurve-np.array(cam.location);points[:,1:]*=-1
        uv=points[:,:2]/points[:,2,None]*f+K[:2,2]
        np.save(out/(name+'_centerline_gt_px.npy'),uv)
        c=calibration['cameras'][name]
        # Verify Blender projection and exported pinhole intrinsics agree.
        from bpy_extras.object_utils import world_to_camera_view
        bpy.context.view_layer.update()
        errors=[]
        for i in range(0,len(gtcurve),40):
            p=world_to_camera_view(scene,cam,Vector(gtcurve[i]))
            errors.append(float(np.linalg.norm(np.array([p.x*w-.5,(1-p.y)*h-.5])-uv[i])))
        c['projection_max_error_px']=max(errors);assert max(errors)<.001,errors
    (out/'calibration.json').write_text(json.dumps(calibration,indent=2)+'\n')
    # A separate presentation camera is used only after stereo/GT have been saved.
    preview_data=bpy.data.cameras.new('Presentation_only');preview=bpy.data.objects.new('Presentation_only',preview_data);scene.collection.objects.link(preview)
    preview.location=(.09,-.10,.14);preview.rotation_euler=(-preview.location).to_track_quat('-Z','Y').to_euler()
    preview_data.type='ORTHO';preview_data.ortho_scale=.10;preview_data.clip_start=.001
    scene.camera=preview;scene.render.resolution_x=1200;scene.render.resolution_y=1000
    scene.render.filepath=str(out/'perspective.png');bpy.ops.render.render(write_still=True)
    print('STEREO_AND_GROUND_TRUTH_READY',flush=True)


if __name__=='__main__':
    main(sys.argv[sys.argv.index('--')+1])
