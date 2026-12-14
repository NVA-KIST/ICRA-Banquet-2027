"""Front-facing horizontal booth controls and selective updates of existing assets."""
import json


DEFAULT_LAYOUT = {'labels': ['START', 'SUCCESS', 'FAIL', 'E-STOP'],
                  'offsets_x_m': [-.09, -.03, .03, .09], 'drop_from_top_m': .065,
                  'panel_width_m': .24, 'panel_depth_m': .025, 'panel_height_m': .058}


def layout(center, cabinet_depth, config):
    x, y, z = center
    front = y - cabinet_depth / 2
    row_z = z - config['drop_from_top_m']
    panel = (x, front - config['panel_depth_m'] / 2, row_z)
    buttons = [(x + dx, front - config['panel_depth_m'] - .0075, row_z)
               for dx in config['offsets_x_m']]
    return panel, buttons


def update_assets(config, root):
    import bpy
    from pxr import Usd, UsdGeom, Gf
    settings = config['design'].get('buttons', DEFAULT_LAYOUT)
    blend = root / config['asset_dir'] / 'banquet.blend'
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    changed = {}
    targets = set()
    for station in config['stations']:
        sid = station['id']
        targets.update([sid + '_Vertical_Button_Panel'] + [sid + '_Button_' + label for label in settings['labels']])
    preserved = {o.name: tuple(v for row in o.matrix_basis for v in row)
                 for o in scene.objects if o.name not in targets}
    for station in config['stations']:
        sid = station['id']; cab = scene.objects[sid + '_Cabinet_top']
        panel_pos, button_pos = layout(cab.matrix_world.translation, cab.dimensions.y, settings)
        panel = scene.objects[sid + '_Vertical_Button_Panel']
        panel.location = panel_pos
        panel.dimensions = (settings['panel_width_m'], settings['panel_depth_m'], settings['panel_height_m'])
        panel['layout'] = 'horizontal_front'
        changed[panel.name] = None
        for label, pos in zip(settings['labels'], button_pos):
            obj = scene.objects[sid + '_Button_' + label]; obj.location = pos
            changed[obj.name] = None
    bpy.context.view_layer.update()
    for name in changed: changed[name] = scene.objects[name].matrix_world.copy()
    assert all(tuple(v for row in scene.objects[name].matrix_basis for v in row) == old for name, old in preserved.items())
    # Keep mesh data and authored robot animation unchanged; update only transforms.
    stage = Usd.Stage.Open(str(root / config['usd_dir'] / 'banquet.usdc'))
    for name, matrix in changed.items():
        prim = stage.GetPrimAtPath('/World/' + name.replace('-', '_'))
        assert prim.IsValid(), name
        xf = UsdGeom.Xformable(prim); xf.ClearXformOpOrder()
        xf.AddTransformOp(opSuffix='horizontalFrontControls').Set(Gf.Matrix4d([list(row) for row in matrix.transposed()]))
    stage.GetRootLayer().Save()
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(blend))
    report = {'layout': 'horizontal_front', 'labels_left_to_right': settings['labels'],
              'changed_objects': sorted(changed), 'preserved_other_transforms': len(preserved)}
    (root / config['output_dir'] / 'button_update.json').write_text(json.dumps(report, indent=2) + '\n')
    print('BOOTH_BUTTONS_UPDATED', json.dumps(report), flush=True)
