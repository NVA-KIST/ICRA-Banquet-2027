"""Assemble the banquet booth from adopted assets, preserving source files.

Run scripts/assets/build_asset.py --asset banquet_booth.
Existing output is updated only when update_existing is enabled in the configuration.
"""
import hashlib
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_d405 import mat, collect, box, cyl, camera, save

ROOT = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser()
parser.add_argument('--config', default=str(ROOT / 'config/booth/banquet_booth.json'))
parser.add_argument('--update-scope', choices=['monitor_expressions', 'monitor_working', 'buttons'])
args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])
C = json.loads(Path(args.config).read_text())
if args.update_scope=='monitor_working':
    from monitor_expressions import update_working_state
    update_working_state(C,ROOT)
    sys.exit(0)
if args.update_scope=='buttons':
    from banquet_buttons import update_assets
    update_assets(C,ROOT)
    sys.exit(0)
if args.update_scope=='monitor_expressions':
    from monitor_expressions import update_assets
    update_assets(C,ROOT)
    sys.exit(0)
if C.get('design_variant'):
    from banquet_design import build_design
    build_design(C, ROOT, Path(args.config))
    if C.get('design', {}).get('monitors', {}).get('working_expression'):
        from monitor_expressions import update_working_state
        update_working_state(C,ROOT)
    sys.exit(0)
OUT = ROOT / C['asset_dir']
RESULT = ROOT / C['output_dir']
USD = ROOT / C['usd_dir']


def text(body, loc, size, collection, material, name=None, rot=(math.pi / 2, 0, 0)):
    data = bpy.data.curves.new(name or body, 'FONT')
    data.body = body
    data.size = size
    data.align_x = 'CENTER'
    data.align_y = 'CENTER'
    data.extrude = .0003
    data.font = FONT
    obj = bpy.data.objects.new(name or body, data)
    collection.objects.link(obj)
    obj.location = loc
    obj.rotation_euler = rot
    data.materials.append(material)
    return obj


def line(name, points, radius, collection, material, closed=False):
    data = bpy.data.curves.new(name, 'CURVE')
    data.dimensions = '3D'
    data.bevel_depth = radius
    data.bevel_resolution = 3
    spline = data.splines.new('POLY')
    spline.points.add(len(points) - 1)
    for p, xyz in zip(spline.points, points):
        p.co = (*xyz, 1)
    spline.use_cyclic_u = closed
    obj = bpy.data.objects.new(name, data)
    collection.objects.link(obj)
    data.materials.append(material)
    return obj


def neon(name, rgb, strength=2.2):
    material = mat(name, rgb, .12, .3)
    node = material.node_tree.nodes.get('Principled BSDF')
    node.inputs['Emission Color'].default_value = (*rgb, 1)
    node.inputs['Emission Strength'].default_value = strength
    return material


def freeze_obj(obj, graph, collection, name):
    ev = obj.evaluated_get(graph)
    if obj.type in {'MESH', 'CURVE', 'FONT'}:
        data = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=graph)
    else:
        data = obj.data.copy() if obj.data else None
    new = bpy.data.objects.new(name, data)
    collection.objects.link(new)
    new.matrix_world = ev.matrix_world
    return new


def append_scene(path, scene_name):
    with bpy.data.libraries.load(str(path), link=False) as (_, dst):
        dst.scenes = [scene_name]
    return dst.scenes[0]


def candy_template(sample):
    path = ROOT / 'assets/dalgona/intact' / sample / 'model.blend'
    hashes[str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
    with bpy.data.libraries.load(str(path), link=False) as (src, dst):
        dst.objects = [n for n in src.objects if n.startswith('Dalgona')]
    obj = max((o for o in dst.objects if o.type == 'MESH'), key=lambda o: len(o.data.vertices))
    scene.collection.objects.link(obj)
    obj.parent = None
    obj.rotation_mode = 'XYZ'
    obj.matrix_world = Matrix.Identity(4)
    bpy.context.view_layer.update()
    thin_axis = min(range(3), key=lambda i: obj.dimensions[i])
    if thin_axis == 1:
        obj.rotation_euler.x = -math.pi / 2
    elif thin_axis == 0:
        obj.rotation_euler.y = math.pi / 2
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    obj.select_set(False)
    # glTF-derived photo models have split vertices per triangle.
    # Weld coincident geometry without collapsing faces or UV loop coordinates.
    if len(obj.data.vertices) > 200000:
        import bmesh
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-8)
        bm.to_mesh(obj.data)
        bm.free()
    bpy.context.view_layer.update()
    bounds = [Vector(p) for p in obj.bound_box]
    center = (Vector([min(p[i] for p in bounds) for i in range(3)]) + Vector([max(p[i] for p in bounds) for i in range(3)])) / 2
    factor = .075 / max(obj.dimensions.x, obj.dimensions.y)
    for vert in obj.data.vertices:
        vert.co = (vert.co - center) * factor
    data = obj.data
    data.name = 'Candy_' + sample
    bpy.data.objects.remove(obj, do_unlink=True)
    return data


def put_candy(sample, center, collection, name):
    obj = bpy.data.objects.new(name, templates[sample])
    collection.objects.link(obj)
    obj.location = center
    obj['source_sample'] = sample
    obj['nominal_diameter_m'] = .075
    return obj


if (OUT / 'banquet.blend').exists() and not C.get('update_existing', False):
    raise FileExistsError('Choose an unused asset_dir version in config/booth/banquet_booth.json')
for directory in [OUT, RESULT, USD]:
    directory.mkdir(parents=True, exist_ok=True)
hashes = {}
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.name = 'Banquet_Booth'
FONT = bpy.data.fonts.load('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')
FONT.pack()
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 1
scene.frame_start = 1
scene.frame_end = C['frames']
scene.render.fps = C['fps']

source_path = ROOT / C['station_source']
hashes[C['station_source']] = hashlib.sha256(source_path.read_bytes()).hexdigest()
src = append_scene(source_path, 'Robot_Station')
bpy.context.window.scene = src
src.frame_set(1)
bpy.context.view_layer.update()
reference = next(o for o in src.objects if 'REFERENCE_Dalgona' in o.name)
reference_bounds = [reference.matrix_world @ Vector(v) for v in reference.bound_box]
station_candy_center = (Vector([min(v[i] for v in reference_bounds) for i in range(3)]) +
                        Vector([max(v[i] for v in reference_bounds) for i in range(3)])) / 2
station_info = json.loads(source_path.with_name('asset_info.json').read_text())
eligible = [o for o in src.objects if not o.hide_render and o.type in {'MESH', 'CURVE', 'FONT', 'CAMERA'}
            and not o.name.startswith('Backdrop_')
            and 'REFERENCE_Dalgona' not in o.name
            and (o.type != 'CAMERA' or o.name in {'D405_Left', 'D405_Right', 'ZED_Left', 'ZED_Right'})]
matrices = {o.name: [] for o in eligible}
tips = []
for frame in range(1, C['frames'] + 1):
    src.frame_set(frame)
    bpy.context.view_layer.update()
    for obj in eligible:
        matrices[obj.name].append(obj.matrix_world.copy())
    tips.append(list(src.objects['NCELL_needle_tip_actual'].matrix_world.translation))
src.frame_set(1)
bpy.context.view_layer.update()
graph = bpy.context.evaluated_depsgraph_get()
assembly = []
station_candies = []
for station in C['stations']:
    col = collect(station['id'] + '_' + station['shape'].upper(), scene)
    shift = Matrix.Translation(station['offset_m'])
    for obj in eligible:
        copy = freeze_obj(obj, graph, col, station['id'] + '_' + obj.name)
        samples = matrices[obj.name]
        moving = any(any(abs(samples[i][r][c] - samples[0][r][c]) > 1e-7 for r in range(4) for c in range(4)) for i in [59, 83, 131])
        copy.rotation_mode = 'QUATERNION'
        if moving:
            for frame, transform in enumerate(samples, 1):
                copy.matrix_world = shift @ transform
                copy.keyframe_insert('location', frame=frame)
                copy.keyframe_insert('rotation_quaternion', frame=frame)
                copy.keyframe_insert('scale', frame=frame)
        copy.matrix_world = shift @ samples[0]
        copy['source_object'] = obj.name
    assembly.append((station, col))
bpy.context.window.scene = scene
bpy.data.scenes.remove(src)
templates = {sample: candy_template(sample) for sample in ['umbrella_1', 'star_1', 'circle_1']}
for station, col in assembly:
    center = station_candy_center + Vector(station['offset_m'])
    station_candies.append(put_candy(station['sample'], center, col, station['id'] + '_Dalgona_' + station['sample']))

# Reuse scoring hardware, remove its incorrectly oriented reference candy.
source_path = ROOT / C['scoring_source']
hashes[C['scoring_source']] = hashlib.sha256(source_path.read_bytes()).hexdigest()
src = append_scene(source_path, 'Scoring_Zone')
bpy.context.window.scene = src
bpy.context.view_layer.update()
graph = bpy.context.evaluated_depsgraph_get()
scoring = collect('SCORING', scene)
shift = Matrix.Translation(C['scoring_offset_m'])
for obj in src.objects:
    if obj.hide_render or obj.name == 'REFERENCE_Dalgona' or obj.type not in {'MESH', 'CURVE', 'FONT', 'LIGHT', 'CAMERA'}:
        continue
    if obj.type == 'CAMERA' and obj.name != 'Evaluation_Camera':
        continue
    if obj.type == 'LIGHT' and obj.name != 'Evaluation soft light':
        continue
    copy = freeze_obj(obj, graph, scoring, 'Score_' + obj.name)
    copy.matrix_world = shift @ obj.matrix_world
bpy.context.window.scene = scene
bpy.data.scenes.remove(src)
for case in C['scoring_cases']:
    pos = Vector(C['scoring_offset_m']) + Vector((-.06, -.03, .828))
    candy = put_candy(case['sample'], pos, scoring, 'Score_Dalgona_' + case['sample'])
    # Use visibility keys so USD and Blender expose precisely the same case.
    for frame in range(1, C['frames'] + 1):
        hidden = not case['first_frame'] <= frame <= case['last_frame']
        candy.hide_render = hidden
        candy.hide_viewport = hidden
        candy.keyframe_insert('hide_render', frame=frame)
        candy.keyframe_insert('hide_viewport', frame=frame)

decor = collect('BOOTH_ARCHITECTURE', scene)
participants = collect('PARTICIPANT_TABLE', scene)
views = collect('CAMERAS_AND_LIGHTS', scene)
purple = mat('Booth aubergine', (.035, .016, .055), .15, .48)
dark = mat('Deep charcoal', (.009, .006, .018), .1, .5)
floor = mat('Booth floor', C.get('floor_color', [.075, .034, .085]), .1, .6)
blue = mat('Participant cobalt', (.024, .16, .43), .28, .3)
pink = neon('Pink neon', (.9, .025, .25))
cyan = neon('Cyan neon', (.025, .6, .9))
white = neon('Warm white signage', (.8, .9, 1), 1)
amber = mat('Dalgona emblem caramel', (.52, .19, .035), .08, .4)
brown = mat('Emblem groove', (.12, .035, .004), .03, .7)
layout=C['layout'];width=layout['booth_width_m'];wall_h=layout['wall_height_m']
box('Booth_Floor', layout['floor_center_m'], (width, layout['floor_depth_m'], .09), decor, None, floor, .025)
box('Backdrop', (0, .66, wall_h/2), (width, .10, wall_h), decor, None, purple, .01)
box('Header', (0, .60, wall_h+.16), (width, .16, .40), decor, None, dark, .012)
box('Header_Pink_Line', (0, .50, wall_h-.045), (width, .018, .012), decor, None, pink)
text('DALGONA GAME', (0, .50, wall_h+.19), .32, decor, white)
text('ICRA 2027  /  ROBOTICS x PLAY', (0, .49, wall_h+.015), .042, decor, white)
for z in [i * .13 for i in range(1, int(wall_h/.13))]:
    box('Wall_Mortar', (0, .605, z), (width-.05, .003, .002), decor, None, dark, 0)
brand_x=-width/2+.19
box('Left_Brand_Pillar', (brand_x, .30, wall_h/2), (.18, .32, wall_h), decor, None, dark, .02)
line('Brand_Frame', [(brand_x-.07,.12,.08),(brand_x-.07,.12,wall_h-.08),(brand_x+.07,.12,wall_h-.08),(brand_x+.07,.12,.08)], .006, decor,pink,True)
text('E U L J I - R O', (brand_x,.10,wall_h/2), .085, decor, white, rot=(math.pi/2,-math.pi/2,0))
# The large emblem occupies its own horizontal bay between R01 and R02.
mx,my,mz=layout['medallion_center_m']
med = cyl('Wall_Dalgona_Emblem', (mx,my,mz), .74,.035,decor,None,amber,(math.pi/2,0,0),n=128)
ringpts=[(mx+.83*math.cos(a),my-.03,mz+.83*math.sin(a)) for a in [i*math.tau/128 for i in range(128)]]
line('Emblem_Cyan_Halo',ringpts,.012,decor,cyan,True)
assert layout['medallion_pattern']=='triangle'
triangle=[(mx,my-.03,mz+.46),(mx-.39837,my-.03,mz-.23),(mx+.39837,my-.03,mz-.23)]
line('Emblem_Triangle',triangle,.012,decor,brown,True)
# Decorative LED row shares the medallion centre height, with two icons on its left.
leds=C['wall_leds'];led_x=leds['centers_x_m'];led_z=leds['center_z_m'];led_y=leds['front_y_m'];led_r=leds['radius_m']
assert leds['order']==['umbrella','star','triangle','circle','square']
assert len(led_x)==5 and all(a<b for a,b in zip(led_x,led_x[1:]))
for shape,x in zip(leds['order'],led_x):
    if shape=='umbrella':
        points=[(x+led_r*math.cos(a),led_y,led_z+.05+led_r*.75*math.sin(a)) for a in [i*math.pi/40 for i in range(41)]]
        line('Umbrella_Neon',points,.008,decor,pink,True)
        line('Umbrella_Neon_Handle',[(x,led_y,led_z+.05),(x,led_y,led_z-.14),(x-.035,led_y,led_z-.19),(x-.08,led_y,led_z-.19)],.008,decor,pink)
    elif shape=='star':
        points=[(x+(led_r if i%2==0 else led_r*.44)*math.sin(i*math.pi/5),led_y,led_z+(led_r if i%2==0 else led_r*.44)*math.cos(i*math.pi/5)) for i in range(10)]
        line('Star_Neon',points,.008,decor,pink,True)
    elif shape=='triangle':
        line('Triangle_Neon',[(x,led_y,led_z+led_r),(x-led_r*.866,led_y,led_z-led_r*.5),(x+led_r*.866,led_y,led_z-led_r*.5)],.008,decor,pink,True)
    elif shape=='circle':
        points=[(x+led_r*math.cos(a),led_y,led_z+led_r*math.sin(a)) for a in [i*math.tau/64 for i in range(64)]]
        line('Circle_Neon',points,.008,decor,pink,True)
    elif shape=='square':
        d=led_r*.85
        line('Square_Neon',[(x-d,led_y,led_z-d),(x+d,led_y,led_z-d),(x+d,led_y,led_z+d),(x-d,led_y,led_z+d)],.008,decor,pink,True)
assert abs(led_z-mz)<1e-6
led_halfwidths=[led_r+.008,led_r*math.sin(math.tau/5)+.008,led_r*.866+.008,led_r+.008,led_r*.85+.008]
led_bounds=[(x-h,x+h) for x,h in zip(led_x,led_halfwidths)]
led_clearances={}
for name,bounds,items in [('left',(brand_x+.09,mx-.842),led_bounds[:2]),('right',(mx+.842,C['scoring_offset_m'][0]-C.get('scoring_half_width_m',.301)),led_bounds[2:])]:
    intervals=[(bounds[0],bounds[0])]+items+[(bounds[1],bounds[1])]
    clearances=[b[0]-a[1] for a,b in zip(intervals,intervals[1:])]
    assert min(clearances)>.18 and max(clearances)-min(clearances)<1e-6,clearances
    led_clearances[name]=clearances
assert led_z+led_r+.008<wall_h-.045
# Front participant table and four stools.
tx,ty,tz=C['participant_table']['center_m'];r=C['participant_table']['radius_m']
cyl('Experience_Table_Top',(tx,ty,tz),r,.045,participants,None,blue,n=128)
cyl('Experience_Table_Column',(tx,ty,(tz-.0225)/2),.075,tz-.0225,participants,None,blue)
cyl('Experience_Table_Foot',(tx,ty,.035),.34,.07,participants,None,blue,n=96)
line('Table_Cyan_Rim',[(tx+r*math.cos(a),ty+r*math.sin(a),tz+.024) for a in [i*math.tau/128 for i in range(128)]],.005,participants,cyan,True)
seat=C['participant_table'];seat_z=seat['seat_height_m']-seat['seat_thickness_m']/2
for i,a in enumerate([math.radians(x) for x in [205,250,290,335]]):
    x=tx+seat['seat_distance_m']*math.cos(a);y=ty+seat['seat_distance_m']*math.sin(a)
    stem_h=seat['seat_height_m']-seat['seat_thickness_m']
    cyl('Stool_Stem_'+str(i),(x,y,stem_h/2),.055,stem_h,participants,None,purple)
    cyl('Stool_Seat_'+str(i),(x,y,seat_z),seat['seat_diameter_m']/2,seat['seat_thickness_m'],participants,None,pink,n=64)
for i,sample in enumerate(C['participant_table']['samples']):
    x=tx+(i-1)*.42;y=ty-.10
    cyl('Participant_Tray_'+str(i),(x,y,tz+.030),.065,.010,participants,None,dark,n=64)
    put_candy(sample,(x,y,tz+.038),participants,'Participant_'+sample)
    text(sample.replace('_1','').upper(),(x,y-.12,tz+.025),.023,participants,white,rot=(0,0,0))
text('02  /  PLAY TABLE',(tx,ty-.60,tz+.025),.05,participants,white,rot=(0,0,0))
# Score monitor uses the requested layout but never claims a computed score.
sx,sy,sz=C['scoring_offset_m']
if C.get('add_legacy_score_monitor', True):
    box('Score_Monitor_Stand',(sx,sy+.08,1.36),(.045,.06,.25),scoring,None,dark,.003)
    box('Score_Monitor',(sx,sy,1.58),(.59,.055,.34),scoring,None,dark,.012)
    line('Score_Monitor_Cyan',[(sx-.295,sy-.035,1.41),(sx-.295,sy-.035,1.75),(sx+.295,sy-.035,1.75),(sx+.295,sy-.035,1.41)],.006,scoring,cyan,True)
    text('DEMO',(sx,sy-.04,1.62),.105,scoring,white)
    text('SCORE  /  NOT CONNECTED',(sx,sy-.041,1.49),.020,scoring,cyan)
text('03 / SCORING',(sx,.52,1.96),.070,decor,white)
text('RFID  >  CAPTURE  >  SCORE',(sx,.52,1.84),.025,decor,cyan)
# Directional floor wayfinding.
line('To_Scoring',[(.2,-2.25,.008),(2.7,-2.25,.008),(3.7,-1.0,.008)],.008,decor,cyan)
line('To_Scoring_Arrow',[(3.43,-1.05,.008),(3.7,-1,.008),(3.68,-1.27,.008)],.008,decor,cyan)

front=camera('Booth_Front',layout['front_eye_m'],layout['front_target_m'],scene,views,48)
front.data.type='ORTHO';front.data.ortho_scale=layout['front_ortho_scale_m']
overview=camera('Booth_Overview',layout['overview_eye_m'],layout['overview_target_m'],scene,views,48)
overview.data.type='ORTHO';overview.data.ortho_scale=layout['overview_ortho_scale_m']
camera('Scoring_Close',(sx+.85,-1.65,1.65),(sx,sy,1.0),scene,views,52)
camera('Participant_Close',(tx,ty-2.1,2.8),(tx,ty,tz),scene,views,48)
for station,col in assembly:
    x,y,z=station_candies[len([a for a,b in assembly if a['id']<station['id']])].location
    camera(station['id']+'_Work_Close',(x+.32,y-.42,z+.36),(x,y,z+.055),scene,views,50)
    cam=camera(station['id']+'_Candy_Top',(x,y,z+.06),(x,y,z),scene,views,50)
    cam.data.type='ORTHO';cam.data.ortho_scale=.125
for name,location,power,size in [('Key',(-1,-3,5),1100,5),('Fill',(4,-1,3.5),700,4),('Rim',(-3,.1,3),500,3)]:
    data=bpy.data.lights.new('Booth_'+name,'AREA');obj=bpy.data.objects.new(data.name,data);views.objects.link(obj)
    obj.location=location;obj.rotation_euler=(Vector((0,0,.6))-obj.location).to_track_quat('-Z','Y').to_euler()
    data.energy=power;data.shape='DISK';data.size=size
scene.world=bpy.data.worlds.new('Banquet ambient');scene.world.use_nodes=True
scene.world.node_tree.nodes['Background'].inputs[0].default_value=(*C.get('world_color',[.10,.12,.18]),1)
scene.world.node_tree.nodes['Background'].inputs[1].default_value=C.get('world_strength',.22)
scene.render.engine='CYCLES';scene.cycles.samples=32;scene.cycles.use_denoising=True
scene.render.resolution_x=1920;scene.render.resolution_y=1080;scene.render.resolution_percentage=100
scene.render.image_settings.file_format='JPEG';scene.render.image_settings.quality=95
scene.camera=front;scene.frame_set(1)
scene['scope']=C['assumptions']
for phase in C['phases']:scene.timeline_markers.new(phase['name'],frame=phase['frame'])
for screen in bpy.data.screens:
    for area in screen.areas:
        if area.type=='VIEW_3D':
            area.spaces.active.region_3d.view_perspective='CAMERA'
            area.spaces.active.region_3d.view_camera_zoom=30
            area.spaces.active.clip_start=.001
            area.spaces.active.overlay.show_overlays=False
            area.spaces.active.shading.type='MATERIAL'
bpy.context.view_layer.update()
checks={'robot_count':3,'stations':C['stations'],'scoring_cases':C['scoring_cases'],'source_sha256':hashes,
        'frames':192,'fps':24,'object_count':len(scene.objects),'tip_local_world_by_frame':tips,
        'candy_bounds':{o.name:list(o.dimensions) for o in station_candies},'scope':C['assumptions']}
print('CANDY_BOUNDS', checks['candy_bounds'], flush=True)
assert all(abs(o.dimensions.z-.006)<.0002 and abs(o.dimensions.x-.075)<.001 for o in station_candies)
# Validate the requested horizontal sequence over the entire animation.
geometry_types={'MESH','CURVE','FONT'}
span={st['id']:[float('inf'),float('-inf')] for st in C['stations']}
for frame in range(1,C['frames']+1):
    scene.frame_set(frame);bpy.context.view_layer.update()
    for st,col in assembly:
        for obj in col.objects:
            if obj.type not in geometry_types:continue
            xs=[(obj.matrix_world@Vector(v)).x for v in obj.bound_box]
            span[st['id']][0]=min(span[st['id']][0],min(xs))
            span[st['id']][1]=max(span[st['id']][1],max(xs))
score_x=[(o.matrix_world@Vector(v)).x for o in scoring.objects if o.type in geometry_types for v in o.bound_box]
ordered=[('R01',span['R01']),('Large_Dalgona',[mx-.842,mx+.842]),('R02',span['R02']),('R03',span['R03']),('Scoring',[min(score_x),max(score_x)])]
gaps=[{'left':a[0],'right':b[0],'gap_m':b[1][0]-a[1][1]} for a,b in zip(ordered,ordered[1:])]
print('LAYOUT_GAPS',gaps,flush=True)
assert all(g['gap_m']>=layout['minimum_horizontal_gap_m'] for g in gaps),gaps
assert not any('Label_Panel' in o.name for o in scene.objects)
assert not any(o.type=='FONT' and ('/ UMBRELLA' in o.data.body or '/ STAR' in o.data.body or '/ CIRCLE' in o.data.body or 'M1013  /' in o.data.body) for o in scene.objects)
checks['horizontal_bay_bounds_m']=dict(ordered)
checks['medallion_pattern']=layout['medallion_pattern']
checks['independent_wall_leds']=leds
checks['wall_led_clear_gaps_m']=led_clearances
assert 'Emblem_Umbrella_Cap' not in scene.objects
assert all(name in scene.objects for name in ['Emblem_Triangle','Umbrella_Neon','Star_Neon','Triangle_Neon','Circle_Neon','Square_Neon'])
checks['horizontal_clearance_all_192_frames']=gaps
checks['furniture_dimensions_m']={'table_top':.75,'table_diameter':r*2,'seat_top':seat['seat_height_m'],'seat_diameter':seat['seat_diameter_m']}
checks['station_dimensions_m'] = {'cabinet_top': station_info['cabinet_height_m'],
    'robot_platform': station_info['platform_size_m'][2],
    'candy_center': station_candy_center.z,
    'candy_bottom': min((station_candies[0].matrix_world @ Vector(v)).z for v in station_candies[0].bound_box),
    'candy_top': max((station_candies[0].matrix_world @ Vector(v)).z for v in station_candies[0].bound_box)}
checks['legacy_monitor_stand_absent'] = 'Score_Monitor_Stand' not in scene.objects
checks['source_files_unchanged']=all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h for p,h in hashes.items())
assert checks['source_files_unchanged']
scene.frame_set(1)

# Remove unused imported scene datablocks so only the assembled scene is exported.
for other in list(bpy.data.scenes):
    if other!=scene:bpy.data.scenes.remove(other)
save(OUT/'banquet.blend')
(OUT/'asset_info.json').write_text(json.dumps(C,indent=2)+'\n')
(RESULT/'assembly_validation.json').write_text(json.dumps(checks,indent=2)+'\n')
print('BANQUET_BLEND_SAVED',flush=True)
# All meshes, text, cameras, materials and baked transforms travel together.
from export_scene_usd import export_scene_usd
export_scene_usd(USD/'banquet.usdc')
print('BANQUET_USD_SAVED',flush=True)
