"""Configurable booth design revisions, retaining adopted hardware and source files.

Called by build_banquet_booth.py through the common build_asset entry point.
All measurements are metres; front is -Y, up is +Z.
"""
import hashlib
import json
import math
import re
from collections import deque
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector
from bpy_extras.object_utils import world_to_camera_view

from build_d405 import mat, collect, box, cyl, camera, save
from export_scene_usd import export_scene_usd


def principled(material):
    return next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')


class Design:
    def __init__(self, config, root):
        self.c, self.root = config, root
        self.d = config['design']
        self.out, self.result = root/config['asset_dir'], root/config['output_dir']
        self.source = root/self.d['sources_dir']
        self.s = bpy.context.scene
        self.arch = collect('V03_ARCHITECTURE', self.s)
        self.decor = collect('V03_SIGN_AND_CHARACTERS', self.s)
        self.furniture = collect('V03_FURNITURE', self.s)
        self.screens = collect('V03_MONITORS', self.s)
        self.font = bpy.data.fonts.load('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')
        self.title_font = bpy.data.fonts.load(str(self.source/'GameOfSquids-1GMVL.ttf'))
        self.font.pack(); self.title_font.pack()
        self.dark = mat('V03 matte charcoal', (.012, .014, .019), 0, .82)
        self.wall = mat('V03 corrugated non-emissive black', (.018, .020, .025), 0, .88)
        self.acrylic = mat('V03 satin black acrylic', (.008, .010, .013), 0, .48)
        self.white = mat('V03 sign white', (.9, .93, 1), 0, .55)
        self.sign_pink = mat('V03 title deep pink', self.d['sign']['pink_color_linear'],
                             0, self.d['sign']['pink_roughness'])
        self.backplate_pink = self.emission('V03 sign-matched backplate pink',
                                            self.d['sign']['pink_color_linear'],
                                            self.d['medallion']['backplate_emission_strength'])
        principled(self.backplate_pink).inputs['Roughness'].default_value = self.d['sign']['pink_roughness']
        self.pink = self.emission('V03 pink LED', self.d['pink'], self.d['neon_strength'])
        self.cyan = self.emission('V03 cyan LED', self.d['cyan'], self.d['neon_strength'])
        self.brand = self.emission('V03 shared KIST ROBOTICS blue', self.d['brand_blue'], 1.3)
        self.yellow = self.emission('V03 amber LED', (1, .38, .005), 2)
        self.caramel = mat('V03 matte caramel', (.70, .25, .028), 0, .78)
        self.groove = mat('V03 caramel engraved pattern', (.13, .033, .004), 0, .88)
        self.report = {'scope': config['assumptions'], 'needle_version': config['needle_version']}

    def emission(self, name, rgb, strength):
        m = mat(name, rgb, 0, .4)
        n = principled(m)
        n.inputs['Emission Color'].default_value = (*rgb, 1)
        n.inputs['Emission Strength'].default_value = strength
        return m

    def line(self, name, points, radius, material, col=None, closed=False):
        data = bpy.data.curves.new(name, 'CURVE'); data.dimensions = '3D'
        data.bevel_depth = radius; data.bevel_resolution = 3
        spline = data.splines.new('POLY'); spline.points.add(len(points)-1)
        for p, xyz in zip(spline.points, points): p.co = (*xyz, 1)
        spline.use_cyclic_u = closed
        obj = bpy.data.objects.new(name, data); (col or self.arch).objects.link(obj)
        data.materials.append(material)
        return obj

    def text(self, name, body, pos, size, material, col=None, font=None, max_width=None):
        data = bpy.data.curves.new(name, 'FONT'); data.body = body
        data.font = font or self.font; data.align_x = 'CENTER'; data.align_y = 'CENTER'
        data.size = size; data.extrude = .0005
        obj = bpy.data.objects.new(name, data); (col or self.decor).objects.link(obj)
        obj.location = pos; obj.rotation_euler = (math.pi/2, 0, 0)
        data.materials.append(material)
        bpy.context.view_layer.update()
        if max_width and obj.dimensions.x > max_width:
            obj.scale *= max_width/obj.dimensions.x
        return obj

    def mesh(self, name, vertices, faces, material, col=None):
        data = bpy.data.meshes.new(name); data.from_pydata(vertices, [], faces); data.update()
        obj = bpy.data.objects.new(name, data); (col or self.arch).objects.link(obj)
        data.materials.append(material)
        return obj

    def rectangle(self, name, x, y, z, w, h, radius, material, col=None):
        return self.line(name, [(x-w/2,y,z-h/2),(x+w/2,y,z-h/2),
                               (x+w/2,y,z+h/2),(x-w/2,y,z+h/2)], radius, material, col, True)

    def character_artwork(self, entry):
        """Use the official RGBA artwork without palette reduction or tracing."""
        path=self.root/entry['texture']
        im=bpy.data.images.load(str(path),check_existing=True)
        im.alpha_mode='STRAIGHT';im.colorspace_settings.name='sRGB'
        width_px,height_px=im.size
        assert height_px>=1000, ('Character artwork must retain vector-render detail',path)
        alpha=np.array(im.pixels[:],dtype=np.float32).reshape(height_px,width_px,4)[:,:,3]
        assert alpha.min()==0 and alpha.max()==1, ('Missing cutout alpha',path)
        m=mat('V03 '+entry['name']+' official artwork',(1,1,1),0,.8)
        n=principled(m);n.inputs['Specular IOR Level'].default_value=.1
        tex=m.node_tree.nodes.new('ShaderNodeTexImage');tex.image=im
        tex.interpolation='Linear';tex.extension='CLIP'
        m.node_tree.links.new(tex.outputs['Color'],n.inputs['Base Color'])
        m.node_tree.links.new(tex.outputs['Alpha'],n.inputs['Alpha'])
        x,y,z=entry['center_m'];height=entry['height_m'];width=height*width_px/height_px
        obj=self.mesh(entry['name'],[(x-width/2,y,z-height/2),(x+width/2,y,z-height/2),
                                    (x+width/2,y,z+height/2),(x-width/2,y,z+height/2)],
                      [(0,1,2,3)],m,self.decor)
        uv=obj.data.uv_layers.new(name='UVMap')
        for loop,coord in zip(uv.data,[(0,0),(1,0),(1,1),(0,1)]):loop.uv=coord
        obj['artwork_source']=str((self.source/'seoul_characters_official.ai').relative_to(self.root))+' (page 3)'
        obj['representation']='Official vector artwork rasterized to RGBA; original colors, proportions and alpha'
        self.report.setdefault('characters',[]).append({'name':entry['name'],'texture':entry['texture'],
            'resolution':[width_px,height_px],'alpha_range':[float(alpha.min()),float(alpha.max())],
            'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'palette_reduced':False})
        return obj

    def graphic(self, name, path, center, height, crop=None, monochrome=None):
        """Sample supplied artwork into colored mesh strips, with no opaque white card.

        Flood-fill only background whites, retaining enclosed white socks/eyes.
        This creates actual portable geometry; no generative redrawing of logos.
        """
        im = bpy.data.images.load(str(path), check_existing=False)
        w, h = im.size
        pixels = np.array(im.pixels[:], dtype=np.float32).reshape(h,w,4)[::-1,:,:3]
        if crop:
            x0,y0,x1,y1 = crop; pixels = pixels[y0:y1,x0:x1]
        # Bound monochrome logos to their actual ink, ignoring source margins.
        if monochrome:
            mask = np.min(pixels, axis=2) < .65
            yy,xx = np.nonzero(mask)
            pixels = pixels[yy.min():yy.max()+1,xx.min():xx.max()+1]
        h,w,_ = pixels.shape
        white = np.min(pixels,axis=2) > .70
        bg = np.zeros((h,w),dtype=bool); q = deque()
        for x in range(w): q.extend([(0,x),(h-1,x)])
        for y in range(h): q.extend([(y,0),(y,w-1)])
        while q:
            y,x = q.popleft()
            if y<0 or y>=h or x<0 or x>=w or bg[y,x] or not white[y,x]:continue
            bg[y,x] = True; q.extend([(y-1,x),(y+1,x),(y,x-1),(y,x+1)])
        if monochrome:
            labels = np.where(np.min(pixels,axis=2)<.65,0,-1)
            materials = [monochrome]
        else:
            # Palette follows the user-supplied Seoul model sheet.
            palette = np.array([[.02,.02,.025],[1,1,1],[1,.005,.30],[.01,.49,1],
                                [1,.40,.65],[.85,.86,.88],[1,.74,.03]],dtype=np.float32)
            labels = np.argmin(((pixels[:,:,None,:]-palette[None,None,:,:])**2).sum(axis=3),axis=2)
            labels[bg] = -1
            materials = [mat(name+'_color_'+str(i),tuple(float(v)**2.2 for v in color),0,.6)
                         for i,color in enumerate(palette)]
        vertices, faces, indices = [], [], []
        scale = height/h; cx,cy,cz = center
        for row in range(h):
            start = 0
            while start < w:
                color = int(labels[row,start]); end = start+1
                while end < w and labels[row,end] == color: end += 1
                if color >= 0:
                    x0 = cx+(start-w/2)*scale; x1 = cx+(end-w/2)*scale
                    z0 = cz+(h/2-row-1)*scale; z1 = z0+scale; n = len(vertices)
                    vertices.extend([(x0,cy,z0),(x1,cy,z0),(x1,cy,z1),(x0,cy,z1)])
                    faces.append((n,n+1,n+2,n+3)); indices.append(color)
                start = end
        obj = self.mesh(name,vertices,faces,materials[0],self.decor)
        for m in materials[1:]:obj.data.materials.append(m)
        for p,idx in zip(obj.data.polygons,indices):p.material_index=idx
        obj['artwork_source'] = str(path.relative_to(self.root))
        obj['representation'] = 'Source artwork sampled as colored mesh; background removed geometrically'
        bpy.data.images.remove(im)
        return obj

    def architecture(self):
        L = self.c['layout']; width = L['booth_width_m']; height = L['wall_height_m']
        floor_mat = mat('V03 matte floor', self.c['floor_color'], 0, .85)
        box('Booth_Floor',L['floor_center_m'],(width,L['floor_depth_m'],.09),self.arch,None,floor_mat,.015)
        box('Backdrop',(0,.67,height/2),(width,.12,height),self.arch,None,self.wall,.005)
        # Continuous pleated sheet, real geometry rather than luminous painted lines.
        pitch = self.d['corrugation_pitch_m']; depth = self.d['corrugation_depth_m']
        vertices=[]; faces=[]; count=math.ceil(height/pitch*12)
        # Regular quads avoid interpolating end-cap normals across a whole
        # 9.4 m strip, which produces long jagged highlights in RTX.
        columns=math.ceil(width/self.d['corrugation_max_face_width_m'])
        for i in range(count+1):
            z=height*i/count; y=.585-depth*(.5+.5*math.cos(z/pitch*math.tau))
            vertices.extend([(-width/2+width*j/columns,y,z) for j in range(columns+1)])
            if i:
                for j in range(columns):
                    a=(i-1)*(columns+1)+j;b=i*(columns+1)+j
                    faces.append((a,a+1,b+1,b))
        wall=self.mesh('Corrugated_Wall',vertices,faces,self.wall)
        solid=wall.modifiers.new('Sheet thickness','SOLIDIFY');solid.thickness=.008
        for poly in wall.data.polygons:poly.use_smooth=True
        box('Upper_Black_Background',(0,.72,3.04),(width,.10,1.03),self.arch,None,self.dark,.01)
        for name,z in [('Header_Pink_Line',self.d['header_pink_line_z_m']),('Lower_Pink_Line',.105)]:
            box(name,(0,self.d['header_pink_line_y_m'] if name=='Header_Pink_Line' else .48,z),(width,.022,.021),self.arch,None,self.pink,.006)
        bx=-width/2+.19
        box('Left_Brand_Pillar',(bx,.30,height/2),(.22,.30,height),self.arch,None,self.dark,.025)
        self.rectangle('Brand_Frame',bx,.138,height/2,.15,height-.22,.009,self.pink)
        brand=self.text('EULJIRO','EULJI-RO',(bx,.127,height/2),.14,self.white)
        brand.data.space_character=2.8
        brand.rotation_euler.y=-math.pi/2
        for i,(x,y,z,w,h) in enumerate(self.d['blocks']):
            blockmat=mat(f'V03 block charcoal {i}',(.018+i%3*.007,.019+i%3*.006,.024+i%3*.009),0,.76)
            box(f'Upper_Relief_Block_{i:02}',(x,y,z),(w,.12,h),self.arch,None,blockmat,.004)
        f=self.d['fascia']
        for i,(a,b) in enumerate(f['intervals_x_m']):
            box(f'Black_Acrylic_Fascia_{i}',((a+b)/2,f['y_m'],f['z_m']),
                (b-a,f['depth_m'],f['height_m']),self.arch,None,self.acrylic,.009)
        self.report['wall_emission']=principled(self.wall).inputs['Emission Strength'].default_value

    def medallion(self):
        mx,my,mz=self.c['layout']['medallion_center_m']; d=self.d['medallion']
        r=d['radius_m']; thick=d['thickness_m']
        cyl('Emblem_Pink_LED_Backplate',(mx,my+.082,mz),d['backplate_radius_m'],.026,
            self.arch,None,self.backplate_pink,(math.pi/2,0,0),128)
        medal=cyl('Wall_Dalgona_Emblem',(mx,my,mz),r,thick,self.arch,None,self.caramel,(math.pi/2,0,0),192)
        bevel=medal.modifiers.new('Soft candy edge','BEVEL');bevel.width=.018;bevel.segments=3
        medal.modifiers.new('Face normals','WEIGHTED_NORMAL')
        R=d['arch_radius_m']; y=my-.055; bottom=d['arch_bottom_z_m']
        points=[(mx-R,y,bottom),(mx-R,y,mz)]
        points.extend((mx+R*math.cos(a),y,mz+R*math.sin(a)) for a in np.linspace(math.pi,0,97))
        points.append((mx+R,y,bottom))
        self.line('Emblem_Cyan_Open_Arch',points,.018,self.cyan)
        rr=d['fractal_radius_m']
        triangle=[Vector((mx,my-thick/2-.001,mz+rr)),Vector((mx-rr*.8660254,my-thick/2-.001,mz-rr*.5)),Vector((mx+rr*.8660254,my-thick/2-.001,mz-rr*.5))]
        verts=[];faces=[]
        def recurse(a,b,c,level):
            if level==0:
                n=len(verts);verts.extend([a,b,c]);faces.append((n,n+1,n+2));return
            ab=(a+b)/2;bc=(b+c)/2;ca=(c+a)/2
            recurse(a,ab,ca,level-1);recurse(ab,b,bc,level-1);recurse(ca,bc,c,level-1)
        recurse(*triangle,d['fractal_depth'])
        pattern=self.mesh('Emblem_Sierpinski_Triangle',verts,faces,self.groove)
        solid=pattern.modifiers.new('Pattern inlay thickness','SOLIDIFY');solid.thickness=.001
        self.report['fractal_triangles']=len(faces)
        self.report['medallion_backplate_depth_m']=.082

    def led_row(self):
        d=self.c['wall_leds'];r=d['radius_m'];y=d['front_y_m'];z=d['center_z_m']
        for shape,x in zip(d['order'],d['centers_x_m']):
            if shape=='umbrella':
                points=[(x+r*math.cos(a),y,z+.035+r*.7*math.sin(a)) for a in np.linspace(0,math.pi,49)]
                self.line('Umbrella_Neon',points,.008,self.pink,closed=True)
                pts=[(x,y,z+.035),(x,y,z-.11)]
                pts.extend((x-.035+.035*math.cos(a),y,z-.11-.035*math.sin(a)) for a in np.linspace(0,math.pi,20))
                self.line('Umbrella_Neon_Handle',pts,.008,self.pink)
            elif shape=='star':
                pts=[(x+(r if i%2==0 else .44*r)*math.sin(i*math.pi/5),y,z+(r if i%2==0 else .44*r)*math.cos(i*math.pi/5)) for i in range(10)]
                self.line('Star_Neon',pts,.008,self.pink,closed=True)
            elif shape=='triangle':
                self.line('Triangle_Neon',[(x,y,z+r),(x-r*.866,y,z-r*.5),(x+r*.866,y,z-r*.5)],.008,self.pink,closed=True)
            elif shape=='circle':
                self.line('Circle_Neon',[(x+r*math.cos(a),y,z+r*math.sin(a)) for a in np.linspace(0,math.tau,64,endpoint=False)],.008,self.pink,closed=True)
            else:self.rectangle('Square_Neon',x,y,z,r*1.7,r*1.7,.008,self.pink)
        xs=d['centers_x_m']
        for i,j in [(0,1),(2,3),(3,4)]:
            x=(xs[i]+xs[j])/2
            self.line(f'Shape_Separator_{i}_{j}',[(x,y,z-.18),(x,y,z+.18)],.009,self.pink)

    def sign(self):
        d=self.d['sign'];x,y,z=d['center_m'];w,depth,h=d['size_m'];pink_h=h*d['pink_fraction']
        box('Title_Sign_Housing',(x,y,z),(w,depth,h),self.decor,None,self.dark,.045)
        box('Title_Pink_60_Percent',(x,y-depth/2-.006,z+h/2-pink_h/2),
            (w-.07,.012,pink_h-.025),self.decor,None,self.sign_pink,.008)
        self.rectangle('Title_Thin_Pink_Edge',x,y-depth/2-.014,z,w-.035,h-.035,.004,self.pink,self.decor)
        self.text('DALDONA_GAME',d['title'],(x,y-depth/2-.018,z+h/2-pink_h*.49),.29,self.white,font=self.title_font,max_width=w-.32)
        logo_z=z-h/2+(h-pink_h)/2;face=y-depth/2-.023
        self.graphic('DOOSAN_Official_White',self.source/'doosan_logo.jpg',(x-.54,face,logo_z+.038),.095,monochrome=self.white)
        self.text('ROBOTICS_Blue','R O B O T I C S',(x-.54,face-.001,logo_z-.065),.052,self.brand)
        self.text('Collaboration_X','×',(x+.12,face,logo_z),.16,self.white)
        self.graphic('KIST_Official_Seal_Blue',self.source/'kist_reference.jpg',(x+.66,face,logo_z),.25,monochrome=self.brand)
        for c in self.d['characters']:
            self.character_artwork(c)
        x,y,z=self.d['icons']['warning']
        self.line('Amber_Triangle_Exclamation',[(x-.11,y,z+.15),(x+.11,y,z+.15),(x,y,z-.065)],.009,self.yellow,self.decor,True)
        self.line('Amber_Exclamation_Dot',[(x+.035*math.cos(a),y,z-.14+.035*math.sin(a)) for a in np.linspace(0,math.tau,36,endpoint=False)],.008,self.yellow,self.decor,True)
        x,y,z=self.d['icons']['power'];angle=math.radians(30)
        def spin(dx,dz):return (x+dx*math.cos(angle)+dz*math.sin(angle),y,z-dx*math.sin(angle)+dz*math.cos(angle))
        self.line('Power_30deg_Ring',[spin(.14*math.sin(a),.14*math.cos(a)) for a in np.linspace(math.radians(45),math.radians(315),64)],.014,self.cyan,self.decor)
        self.line('Power_30deg_Stem',[spin(0,.045),spin(0,.20)],.014,self.cyan,self.decor)
        x,y,z=self.d['icons']['heart']
        self.line('Pink_Heart',[(x+.011*16*math.sin(t)**3,y,z+.011*(13*math.cos(t)-5*math.cos(2*t)-2*math.cos(3*t)-math.cos(4*t))) for t in np.linspace(0,math.tau,100,endpoint=False)],.009,self.pink,self.decor,True)
        x,y,z=self.d['icons']['arrow'];self.rectangle('Exit_Frame',x,y,z,.26,.26,.009,self.pink)
        self.line('Exit_Arrow',[(x-.08,y-.002,z),(x+.075,y-.002,z),(x+.005,y-.002,z+.07),(x+.075,y-.002,z),(x+.005,y-.002,z-.07)],.009,self.white)

    def table_and_stools(self):
        d=self.c['participant_table'];x,y,z=d['center_m'];r=d['radius_m']
        blue=mat('V03 plain blue plastic table',(.01,.12,.46),0,.75)
        cyl('Experience_Table_Top',(x,y,z),r,d['top_thickness_m'],self.furniture,None,blue,n=128)
        cyl('Experience_Table_Column',(x,y,(z-.0225)/2),.085,z-.0225,self.furniture,None,blue)
        cyl('Experience_Table_Foot',(x,y,.03),.32,.06,self.furniture,None,blue,n=96)
        for obj in self.s.objects:
            if obj.name.startswith('Participant_') and obj.type=='MESH':
                obj.location.z=d['top_height_m']+.003
        st=self.d['stool'];gray=mat('V03 plain gray molded plastic',st['gray'],0,.78)
        height=st['height_m'];top=st['seat_width_m'];foot=st['foot_width_m'];th=st['seat_thickness_m']
        for i,deg in enumerate([205,250,290,335]):
            a=math.radians(deg);cx=x+d['seat_distance_m']*math.cos(a);cy=y+d['seat_distance_m']*math.sin(a)
            seat=box(f'Stool_{i}_Square_Seat',(cx,cy,height-th/2),(top,top,th),self.furniture,None,gray,.018)
            # A tapered molded shell with four rounded side apertures and foot
            # notches reproduces the plastic stool, rather than a bar-frame chair.
            verts=[(cx+dx*half,cy+dy*half,zz) for half,zz in [(foot/2,0),(top/2,height-th)]
                   for dx,dy in [(-1,-1),(1,-1),(1,1),(-1,1)]]
            shell=self.mesh(f'Stool_{i}_Molded_Shell',verts,
                            [(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)],gray,self.furniture)
            solid=shell.modifiers.new('Plastic wall thickness','SOLIDIFY');solid.thickness=.018
            bpy.context.view_layer.objects.active=shell;bpy.ops.object.modifier_apply(modifier=solid.name)
            for dims,zz,label in [((.225,.80,.255),.24,'front aperture'),((.80,.225,.255),.24,'side aperture'),
                                  ((.255,.80,.09),0,'front feet'),((.80,.255,.09),0,'side feet')]:
                cutter=box('temporary_stool_cut',(cx,cy,zz),dims,self.furniture,None,None,.020)
                mod=shell.modifiers.new(label,'BOOLEAN');mod.operation='DIFFERENCE';mod.object=cutter
                bpy.context.view_layer.objects.active=shell;bpy.ops.object.modifier_apply(modifier=mod.name)
                bpy.data.objects.remove(cutter,do_unlink=True)
            bevel=shell.modifiers.new('Molded rounded edges','BEVEL');bevel.width=.006;bevel.segments=3
            shell.modifiers.new('Plastic normals','WEIGHTED_NORMAL')
            # Small center hand-hole, matching the provided plastic stool reference.
            cutter=cyl('temporary_stool_hole',(cx,cy,height),.011,.10,self.furniture,None,None,n=24)
            boolean=seat.modifiers.new('Handle hole','BOOLEAN');boolean.operation='DIFFERENCE';boolean.object=cutter
            bpy.context.view_layer.objects.active=seat;bpy.ops.object.modifier_apply(modifier=boolean.name)
            bpy.data.objects.remove(cutter,do_unlink=True)
            # Boolean hole faces can be concave ngons. Author explicit triangles
            # so Hydra/RTX displays exactly the same apertures as Cycles.
            for obj in (seat,shell):
                tri=obj.modifiers.new('Portable aperture triangulation','TRIANGULATE')
                tri.ngon_method='BEAUTY'
        self.line('To_Scoring',[(.2,-2.25,.009),(2.7,-2.25,.009),(3.7,-1.0,.009)],.009,self.cyan)
        self.line('To_Scoring_Arrow',[(3.43,-1.05,.009),(3.7,-1,.009),(3.68,-1.27,.009)],.009,self.cyan)

    def buttons(self):
        colors=[(.01,.25,.85),(.005,.70,.12),(1,.35,.005),(.85,.006,.01)]
        self.s.frame_set(self.c['display_frame']);bpy.context.view_layer.update()
        for station in self.c['stations']:
            sid=station['id'];cab=self.s.objects[sid+'_Cabinet_top'];x,y,z=cab.location
            for o in list(self.s.objects):
                if o.name.startswith(sid+'_') and any(k in o.name for k in ['Right_Control_Plate','Button_','Bezel_','Side_Label_','Estop_']):bpy.data.objects.remove(o,do_unlink=True)
            from banquet_buttons import layout, DEFAULT_LAYOUT
            controls=self.d.get('buttons', DEFAULT_LAYOUT)
            panel_pos,button_pos=layout((x,y,z),cab.dimensions.y,controls)
            box(sid+'_Vertical_Button_Panel',panel_pos,(controls['panel_width_m'],controls['panel_depth_m'],controls['panel_height_m']),self.screens,None,self.dark,.009)
            for i,(label,color) in enumerate(zip(['START','SUCCESS','FAIL','E-STOP'],colors)):
                m=self.emission(sid+' button '+label,color,.45)
                cyl(sid+'_Button_'+label,button_pos[i],.016 if i<3 else .02,.015,self.screens,None,m,(math.pi/2,0,0),32)

    def screen_material(self, name, image_path):
        m=mat(name,(1,1,1),0,.72);n=principled(m)
        tex=m.node_tree.nodes.new('ShaderNodeTexImage');tex.image=bpy.data.images.load(str(image_path),check_existing=True)
        m.node_tree.links.new(tex.outputs['Color'],n.inputs['Base Color'])
        m.node_tree.links.new(tex.outputs['Color'],n.inputs['Emission Color'])
        n.inputs['Emission Strength'].default_value=.65
        return m

    def monitors(self):
        d=self.d['monitors'];w=d['width_m'];h=d['height_m'];z=d['z_m'];y=d['y_m'];frac=d['status_fraction']
        image_dir=self.out/'textures';image_dir.mkdir(exist_ok=True)
        self.s.frame_set(self.c['display_frame'])
        self.s.render.resolution_x,self.s.render.resolution_y=d['capture_resolution']
        self.s.render.image_settings.file_format='PNG';self.s.render.image_settings.color_mode='RGB'
        for station in self.c['stations']:
            sid=station['id'];cam=self.s.objects[sid+'_'+d['camera_suffix']]
            self.s.camera=cam;self.s.render.filepath=str(image_dir/(sid+'_work_snapshot.png'))
            bpy.ops.render.render(write_still=True)
        for station,state in zip(self.c['stations'],d['states']):
            sid=station['id'];x=self.s.objects[sid+'_Cabinet_top'].location.x
            box(sid+'_Monitor_Body',(x,y,z),(w,.045,h),self.screens,None,self.dark,.015)
            box(sid+'_Monitor_Wall_Mount',(x,y+.06,z),(.13,.08,.14),self.screens,None,self.acrylic,.004)
            self.rectangle(sid+'_Monitor_Bezel',x,y-.025,z,w-.018,h-.018,.004,self.white,self.screens)
            split=x-w/2+w*frac;face=y-.028
            self.line(sid+'_Screen_Divider',[(split,face,z-h/2+.018),(split,face,z+h/2-.018)],.002,self.brand,self.screens)
            a=split+.009;b=x+w/2-.015;bottom=z-h/2+.018;top=z+h/2-.018
            m=self.screen_material(sid+'_Camera_Snapshot_Display',image_dir/(sid+'_work_snapshot.png'))
            screen=self.mesh(sid+'_Work_Image',[(a,face,bottom),(b,face,bottom),(b,face,top),(a,face,top)],[(0,1,2,3)],m,self.screens)
            uv=screen.data.uv_layers.new(name='UVMap')
            for loop,coord in zip(uv.data,[(0,0),(1,0),(1,1),(0,1)]):loop.uv=coord
            screen['source_camera']=sid+'_'+d['camera_suffix'];screen['source_frame']=self.c['display_frame'];screen['live']=False
            cx=x-w/2+w*frac/2;cy=face-.002;cz=z+.045
            color=self.cyan if state=='SUCCESS' else self.pink
            from monitor_expressions import expression_paths
            for path in expression_paths(state,(cx,cy,cz),d['expression_style']):
                self.line(sid+'_Emoji_'+path['name'],path['points'],path['radius'],self.cyan if path['color']=='cyan' else self.pink,self.screens,path['closed'])
            self.text(sid+'_Status',state,(cx,cy,z-.115),.035,color,self.screens,max_width=w*frac-.022)
            caption='PAUSED' if state=='E-STOP' else 'SNAPSHOT'
            box(sid+'_Snapshot_Caption_Back',((a+b)/2,face-.002,bottom+.027),(b-a-.012,.002,.045),self.screens,None,self.dark,0)
            self.text(sid+'_Snapshot_Label',caption,((a+b)/2,face-.004,bottom+.027),.027,self.white,self.screens)
        self.report['monitors']={'count':3,'status_fraction':frac,'states':d['states'],'live':False,'snapshot_frame':self.c['display_frame']}

    def lighting_and_views(self):
        L=self.c['layout']
        for name,eye,target,scale in [('Booth_Front',L['front_eye_m'],L['front_target_m'],L['front_ortho_scale_m']),('Booth_Overview',L['overview_eye_m'],L['overview_target_m'],L['overview_ortho_scale_m'])]:
            obj=self.s.objects.get(name);obj.location=eye;obj.rotation_euler=(Vector(target)-obj.location).to_track_quat('-Z','Y').to_euler()
            obj.data.type='ORTHO';obj.data.ortho_scale=scale
        for entry in self.d.get('detail_views',[]):
            obj=camera(entry['name'],entry['eye_m'],entry['target_m'],self.s,self.decor)
            obj.data.type='ORTHO';obj.data.ortho_scale=entry['ortho_scale_m']
        world=self.s.world;world.use_nodes=True
        n=next(n for n in world.node_tree.nodes if n.type=='BACKGROUND')
        n.inputs[0].default_value=(*self.c['world_color'],1);n.inputs[1].default_value=self.c['world_strength']
        self.s.render.engine='CYCLES';self.s.cycles.samples=self.d['previews']['samples'];self.s.cycles.use_denoising=True
        self.s.render.resolution_percentage=100;self.s.render.film_transparent=False
        self.s.view_settings.view_transform='AgX'
        self.s.view_settings.exposure=self.d.get('exposure',0)
        self.s.view_settings.gamma=1
        self.s.render.use_compositing=False
        for obj in self.s.objects:
            if obj.type=='LIGHT' and obj.name.startswith('Booth_'):
                obj.data.energy=self.d.get('light_energy_w',{}).get(obj.name,obj.data.energy*self.d.get('light_scale',1))


def replace_robot_hardware(design):
    c=design.c;s=design.s;root=design.root
    # The configured tool workcell includes validated robot motion and optical aim, unlike simply
    # attaching a different bracket to the old side-inspection trajectory.
    for o in list(s.objects):
        if any(o.name.startswith(st['id']+'_') for st in c['stations']):
            raw=o.name[4:]
            if raw.startswith(('NCELL_','MF1013_','D405_','Doosan_Mark')):bpy.data.objects.remove(o,do_unlink=True)
    with bpy.data.libraries.load(str(root/c['needle_workcell']),link=False) as (_,dst):dst.scenes=[c['needle_scene']]
    src=dst.scenes[0];bpy.context.window.scene=src;src.frame_set(c['display_frame']);bpy.context.view_layer.update()
    reference=next(o for o in src.objects if 'REFERENCE_Dalgona' in o.name)
    bounds=[reference.matrix_world@Vector(v) for v in reference.bound_box]
    src_center=Vector([(min(p[i] for p in bounds)+max(p[i] for p in bounds))/2 for i in range(3)])
    eligible=[o for o in src.objects if not o.hide_render and (o.type in {'MESH','FONT','CURVE','CAMERA'} or o.name.endswith(('_needle_tip_actual','_FT_frame','_RG2_mount'))) and
              (o.name.startswith(('NCELL_','MF1013_','D405_','Doosan_Mark')))]
    poses={o.name:[] for o in eligible}
    for frame in range(1,c['frames']+1):
        src.frame_set(frame);bpy.context.view_layer.update()
        for o in eligible:poses[o.name].append(o.matrix_world.copy())
    src.frame_set(c['display_frame']);bpy.context.view_layer.update();graph=bpy.context.evaluated_depsgraph_get()
    geometry={}
    for o in eligible:
        geometry[o.name]=bpy.data.meshes.new_from_object(o.evaluated_get(graph),preserve_all_data_layers=True,depsgraph=graph) if o.type in {'MESH','FONT','CURVE'} else (o.data.copy() if o.data else None)
    bpy.context.window.scene=s;s.frame_set(c['display_frame']);bpy.context.view_layer.update()
    shifts={}
    for st in c['stations']:
        sid=st['id'];col=collect(sid+'_'+c['needle_version'].upper()+'_HARDWARE',s)
        target=s.objects[sid+'_Dalgona_'+st['sample']].matrix_world.translation
        shift=Matrix.Translation(target-src_center);shifts[sid]=list(shift.translation)
        for o in eligible:
            source_name=re.sub(r'\.\d{3}$','',o.name)
            obj=bpy.data.objects.new(sid+'_'+source_name,geometry[o.name]);col.objects.link(obj)
            obj.rotation_mode='QUATERNION';obj['source_asset']=c['needle_workcell'];obj['source_object']=o.name
            samples=poses[o.name];moving=any((samples[f].translation-samples[0].translation).length>1e-7 or samples[f].to_quaternion().rotation_difference(samples[0].to_quaternion()).angle>1e-7 for f in [23,59,83,143,191])
            if moving:
                for frame,pose in enumerate(samples,1):
                    obj.matrix_world=shift@pose
                    for channel in ['location','rotation_quaternion','scale']:obj.keyframe_insert(channel,frame=frame)
            else:obj.matrix_world=shift@samples[0]
    bpy.data.scenes.remove(src)
    design.report['hardware_source']=c['needle_workcell'];design.report['source_to_station_translation_m']=shifts
    # Numerical check that the transformed optical frame still points toward the
    # needle tip and that the candy stays inside both ideal-pinhole camera views.
    checks=[]
    for frame in [1,24,60,84,108,144,192]:
        s.frame_set(frame);bpy.context.view_layer.update()
        for st in c['stations']:
            sid=st['id'];tip=s.objects[sid+'_NCELL_needle_tip_actual'].matrix_world.translation
            candy=s.objects[sid+'_Dalgona_'+st['sample']].matrix_world.translation
            left=s.objects[sid+'_D405_Left'];right=s.objects[sid+'_D405_Right']
            origin=(left.matrix_world.translation+right.matrix_world.translation)/2
            forward=left.matrix_world.to_quaternion()@Vector((0,0,-1))
            angle=math.degrees(forward.angle((tip-origin).normalized()))
            assert angle<2.0,(sid,frame,angle)
            for cam in [left,right]:
                uv=world_to_camera_view(s,cam,candy)
                assert 0<uv.x<1 and 0<uv.y<1 and uv.z>0,(sid,frame,tuple(uv))
            checks.append({'station':sid,'frame':frame,'optical_to_tip_angle_deg':angle})
    design.report['camera_aim_checks']=checks


def build_design(config, root, config_path):
    if config.get('update_scope') == 'robot_hardware':
        return update_hardware_in_place(config, root, config_path)
    out=root/config['asset_dir'];result=root/config['output_dir']
    if (out/'banquet.blend').exists() and not config.get('update_existing'):
        raise FileExistsError('Output exists; explicitly enable update_existing for this design version.')
    out.mkdir(parents=True,exist_ok=True);result.mkdir(parents=True,exist_ok=True)
    source_paths=[config['base_scene'],config['needle_workcell']]
    hashes={p:hashlib.sha256((root/p).read_bytes()).hexdigest() for p in source_paths}
    bpy.ops.wm.open_mainfile(filepath=str(root/config['base_scene']))
    s=bpy.context.scene;s.name='Banquet_Booth';s.frame_set(config['display_frame'])
    # Keep hardware and photo-derived candy assets; replace all old architectural decor.
    for name in ['BOOTH_ARCHITECTURE','PARTICIPANT_TABLE']:
        col=bpy.data.collections.get(name)
        if col:
            for obj in list(col.objects):
                if name=='PARTICIPANT_TABLE' and (obj.name.startswith('Participant_') and not obj.name.startswith('Participant_Tray_')) and obj.type=='MESH':continue
                bpy.data.objects.remove(obj,do_unlink=True)
    d=Design(config,root)
    replace_robot_hardware(d)
    # All actual candy, including the READY tray, has a matte surface.
    for o in s.objects:
        if o.type=='MESH' and ('Dalgona_' in o.name or o.name.startswith('Participant_')):
            for material in o.data.materials:
                if material and material.use_nodes:
                    for n in material.node_tree.nodes:
                        if n.type=='BSDF_PRINCIPLED':
                            for socket,value in [('Roughness',.83),('Metallic',0),('Specular IOR Level',.15)]:
                                if socket in n.inputs:
                                    for link in list(n.inputs[socket].links):material.node_tree.links.remove(link)
                                    n.inputs[socket].default_value=value
    d.architecture();d.medallion();d.led_row();d.sign();d.table_and_stools();d.buttons();d.lighting_and_views()
    d.monitors()
    # Final previews are outputs; the three screen captures are model dependencies.
    s.render.resolution_x,s.render.resolution_y=d.d['previews']['resolution']
    s.render.image_settings.file_format='JPEG';s.render.image_settings.quality=92
    s.frame_set(config['display_frame']);s.camera=s.objects['Booth_Front'];s['scope']=config['assumptions']
    for other in list(bpy.data.scenes):
        if other!=s:bpy.data.scenes.remove(other)
    for phase in list(s.timeline_markers):s.timeline_markers.remove(phase)
    for frame,name in [(1,'INSPECTION'),(24,'APPROACH'),(60,'WORK POSE'),(108,'RETRACT'),(144,'REINSPECTION')]:s.timeline_markers.new(name,frame=frame)
    d.report.update({'source_sha256':hashes,'object_count':len(s.objects),'config':str(config_path.relative_to(root)),
                     'frames':config['frames'],'fps':config['fps'],'source_files_unchanged':all(hashlib.sha256((root/p).read_bytes()).hexdigest()==h for p,h in hashes.items())})
    assert d.report['source_files_unchanged']
    assert len([o for o in s.objects if o.name.endswith('_Angled_Camera_Plate')])==3
    assert not any(o.name in {'Table_Cyan_Rim','Emblem_Cyan_Halo'} for o in s.objects)
    assert principled(d.wall).inputs['Emission Strength'].default_value==0
    save(out/'banquet.blend')
    info=dict(config);info['source_sha256']=hashes;info['implementation']='src/assets/banquet_design.py';info['monitor_live']=False
    (out/'asset_info.json').write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n')
    (result/'assembly_validation.json').write_text(json.dumps(d.report,indent=2)+'\n')
    print('BANQUET_DESIGN_BLEND_SAVED',flush=True)
    # Export before spending time on previews, so an interrupted render never
    # prevents the primary deliverable from reaching disk.
    export_scene_usd(out/'banquet.usdc',cutout_objects=[entry['name'] for entry in d.d['characters']])
    print('BANQUET_DESIGN_USD_SAVED',flush=True)
    names={'Booth_Front':'front','Booth_Overview':'overview','R01_Work_Close':'wrist'}
    names.update({e['name']:e['output_name'] for e in d.d.get('detail_views',[])})
    for name in d.d['previews']['views']:
        s.frame_set(config['display_frame']);s.camera=s.objects[name];s.render.filepath=str(result/(names[name]+'.jpg'))
        bpy.ops.render.render(write_still=True)
        print('BANQUET_DESIGN_PREVIEW',name,flush=True)
    s.camera=s.objects['Booth_Front'];s.frame_set(1)


def update_hardware_in_place(config, root, config_path):
    """Replace hardware in the current booth, preserving all authored decor geometry."""
    if not config.get('update_existing'):
        raise ValueError('Hardware update requires explicit update_existing.')
    out=root/config['asset_dir'];result=root/config['output_dir']
    path=out/'banquet.blend'
    original_hash=hashlib.sha256(path.read_bytes()).hexdigest()
    source=root/config['needle_workcell'];source_hash=hashlib.sha256(source.read_bytes()).hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(path))
    scene=bpy.context.scene;scene.frame_set(config['display_frame']);bpy.context.view_layer.update()
    def hardware(o):
        return any(o.name.startswith(st['id']+'_') for st in config['stations']) and o.name[4:].startswith(('NCELL_','MF1013_','D405_','Doosan_Mark'))
    def signature(o):
        data={'matrix_basis':list(map(list,o.matrix_basis)), 'parent':o.parent.name if o.parent else None, 'type':o.type,
              'materials':[m.name if m else None for m in o.data.materials] if hasattr(o.data,'materials') else []}
        if o.type=='MESH':data['vertices']=[list(v.co) for v in o.data.vertices];data['faces']=[list(p.vertices) for p in o.data.polygons]
        if o.type=='FONT':data['text']=o.data.body
        return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
    preserved={o.name:signature(o) for o in scene.objects if not hardware(o)}
    d=Design.__new__(Design);d.c=config;d.d=config['design'];d.root=root;d.out=out;d.result=result;d.s=scene
    d.report={'scope':config['assumptions'],'needle_version':config['needle_version'],'update_scope':'robot_hardware',
              'previous_booth_sha256':original_hash,'source_sha256':{config['needle_workcell']:source_hash}}
    replace_robot_hardware(d)
    scene.frame_set(config['display_frame']);bpy.context.view_layer.update()
    changed=[n for n,h in preserved.items() if scene.objects.get(n) is None or signature(scene.objects[n])!=h]
    assert not changed, ('Unrelated booth objects changed',changed)
    d.report['unchanged_nonhardware_objects']=len(preserved)
    for col in list(bpy.data.collections):
        if col.name.endswith('_V04_HARDWARE') and not col.objects and not col.children:bpy.data.collections.remove(col)
    for station in config['stations']:
        sid=station['id']
        assert len([o for o in scene.objects if o.name.startswith(sid+'_NCELL_RG2_') and o.type=='MESH'])>=10
        assert scene.objects.get(sid+'_NCELL_FT_Sensor_PROVISIONAL')
        assert not any(o.name.startswith(sid+'_NCELL_') and any(k in o.name for k in ('Spring','Upper_Crosshead','Central_Stem')) for o in scene.objects)
    # Refresh only the existing monitor textures, retaining their meshes and UI.
    render=scene.render;size=(render.resolution_x,render.resolution_y);fmt=render.image_settings.file_format
    render.resolution_x,render.resolution_y=config['design']['monitors']['capture_resolution']
    render.image_settings.file_format='PNG';render.image_settings.color_mode='RGB'
    for station in config['stations']:
        sid=station['id'];image_path=out/'textures'/(sid+'_work_snapshot.png')
        scene.camera=scene.objects[sid+'_'+config['design']['monitors']['camera_suffix']]
        render.filepath=str(image_path);bpy.ops.render.render(write_still=True)
        for image in bpy.data.images:
            if Path(image.filepath).name==image_path.name:
                if image.packed_file:image.unpack(method='REMOVE')
                image.filepath=str(image_path);image.reload();image.pack()
        scene.objects[sid+'_Work_Image']['source_asset']=config['needle_workcell']
    render.resolution_x,render.resolution_y=size;render.image_settings.file_format=fmt
    scene.camera=scene.objects['Booth_Front'];scene['scope']=config['assumptions']
    scene['needle_version']=config['needle_version']
    for other in list(bpy.data.scenes):
        if other!=scene:bpy.data.scenes.remove(other)
    save(path)
    info=json.loads((out/'asset_info.json').read_text());info.update(config)
    info['hardware_update']=d.report;info['monitor_live']=False
    info.setdefault('source_sha256',{})[config['needle_workcell']]=source_hash
    (out/'asset_info.json').write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n')
    (result/'assembly_validation.json').write_text(json.dumps(d.report,indent=2)+'\n')
    export_scene_usd(out/'banquet.usdc',cutout_objects=[e['name'] for e in config['design']['characters']])
    assert hashlib.sha256(source.read_bytes()).hexdigest()==source_hash
    print('BANQUET_HARDWARE_UPDATED',json.dumps(d.report),flush=True)
    names={'Booth_Front':'front','Booth_Overview':'overview','R01_Work_Close':'wrist'}
    for camera_name,filename in names.items():
        scene.frame_set(config['display_frame']);scene.camera=scene.objects[camera_name]
        render.image_settings.file_format='JPEG';render.filepath=str(result/(filename+'.jpg'))
        bpy.ops.render.render(write_still=True)
        print('BANQUET_HARDWARE_PREVIEW',camera_name,flush=True)
