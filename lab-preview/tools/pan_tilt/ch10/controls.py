"""Open this file and run it in the Isaac Sim Script Editor with lab.usda open."""
import omni.ui as ui
import omni.usd
from pxr import UsdGeom

class CameraRigControls:
    def __init__(self):
        self.stage = omni.usd.get_context().get_stage()
        self.lift = self.stage.GetPrimAtPath('/World/Tripod/LiftCarriage')
        if not self.lift:
            raise RuntimeError('Open lab.usda or motion.usda before running the panel.')
        head = self.lift.GetChild('CH10')
        pan = head.GetChild('Pan')
        self.axes = [
            self.lift.GetAttribute('xformOp:translate'),
            pan.GetAttribute('xformOp:rotateZ'),
            pan.GetChild('Tilt').GetAttribute('xformOp:rotateX'),
        ]
        camera = pan.GetChild('Tilt').GetChild('CameraMount').GetChild('ZED')
        self.eyes = [camera.GetChild(side) for side in ('Left', 'Right')]
        offsets = self.axes[0].Get()
        values = [offsets[2] * 1000, self.axes[1].Get(), self.axes[2].Get()]
        self.reference = [0., 0., self.lift.GetAttribute('rig:referenceTiltDeg').Get()]
        self.models = []
        self.window = ui.Window('ZED rig controls', width=390, height=175)
        with self.window.frame:
            with ui.VStack(spacing=5):
                for index, (label, lo, hi) in enumerate([
                    ('Vertical lift (mm)', self.lift.GetAttribute('rig:minOffsetMm').Get(),
                     self.lift.GetAttribute('rig:maxOffsetMm').Get()),
                    ('Pan (deg)', -180., 180.),
                    ('Head tilt (deg)', -55., 90.),
                ]):
                    with ui.HStack():
                        ui.Label(label, width=135)
                        slider = ui.FloatSlider(min=lo, max=hi, step=1. if index == 0 else .5)
                        slider.model.set_value(values[index])
                        slider.model.add_value_changed_fn(lambda model, i=index: self.apply(i, model.as_float))
                        self.models.append(slider.model)
                self.status = ui.Label('')
                ui.Button('Reset to default pose', clicked_fn=self.reset)
        self.refresh()

    def apply(self, index, value):
        if omni.usd.get_context().get_stage() != self.stage:
            self.status.text = 'Stage changed. Run the panel again.'
            return
        self.axes[index].Set((0., 0., value / 1000.) if index == 0 else value)
        self.refresh()

    def refresh(self):
        cache = UsdGeom.XformCache()
        z = sum(cache.GetLocalToWorldTransform(p).ExtractTranslation()[2] for p in self.eyes) / 2
        self.status.text = f'Stereo midpoint height above floor: {z*1000:.0f} mm'

    def reset(self):
        for model, value in zip(self.models, self.reference):
            model.set_value(value)

if 'zed_rig_controls' in globals():
    zed_rig_controls.window.destroy()
zed_rig_controls = CameraRigControls()
