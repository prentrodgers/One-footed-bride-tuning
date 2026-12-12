"""Concert Cameras: a panel in the 3D viewport's sidebar (press N, tab "Cameras") that lists the stage's
cameras in number order, one large button each; a click looks through that camera.

Only the cameras this piece uses are listed (the stage's ensemble_json); tick "All cameras" for the rest.

Run it in Blender's text editor, or let concert_brandenburg.py embed it in the stage it builds
(a text block with Register on, so it comes back when the file is opened with auto-run scripts allowed):

    blender --background Alcorcon_Brandenburg.blend --python concert_camera_panel.py -- --embed
"""
import json
import os
import re
import sys

import bpy

TEXT_NAME = "concert_camera_panel.py"
_NUM = re.compile(r"^Cam (\d+)\b\s*(.*)$")


def piece_cameras():
    """Names of the cameras the stage's ensemble uses (Stage Controls' ensemble_json), or None."""
    ctrl = bpy.data.objects.get("Stage Controls")
    if ctrl is None or "ensemble_json" not in ctrl:
        return None
    ens = json.loads(ctrl["ensemble_json"])
    names = set(ens.get("wide_cams", [])) | set(ens.get("group_cams", {})) | set(ens.get("dolly_cams", []))
    for cams in ens.get("player_cams", {}).values():
        names |= set(cams)
    return names


def stage_cameras(scene, everything=False):
    """[(number, name, label)] of the numbered cameras in number order: this piece's, or all of them."""
    mine = None if everything else piece_cameras()
    out = []
    for ob in scene.objects:
        m = _NUM.match(ob.name)
        if ob.type == 'CAMERA' and m and (mine is None or ob.name in mine):
            out.append((int(m.group(1)), ob.name, m.group(2)))
    return sorted(out)


class CONCERT_OT_look_through(bpy.types.Operator):
    bl_idname = "concert.look_through"
    bl_label = "Look through camera"
    bl_description = "Make this the scene camera and look through it"
    camera: bpy.props.StringProperty()

    def execute(self, context):
        ob = bpy.data.objects.get(self.camera)
        if ob is None:
            self.report({'WARNING'}, f"no camera named {self.camera}")
            return {'CANCELLED'}
        context.scene.camera = ob
        for win in context.window_manager.windows:
            for area in win.screen.areas:
                if area.type == 'VIEW_3D':
                    area.spaces.active.region_3d.view_perspective = 'CAMERA'
                    area.tag_redraw()
        return {'FINISHED'}


class CONCERT_PT_cameras(bpy.types.Panel):
    bl_label = "Concert Cameras"
    bl_idname = "CONCERT_PT_cameras"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Cameras"

    def draw(self, context):
        active = context.scene.camera.name if context.scene.camera else ""
        self.layout.prop(context.scene, "concert_all_cameras")
        cams = stage_cameras(context.scene, context.scene.concert_all_cameras)
        col = self.layout.column(align=True)
        col.scale_y = 1.5
        if not cams:
            col.label(text="No numbered cameras in this scene")
        for num, name, label in cams:
            op = col.operator("concert.look_through", text=f"{num:>3}   {label}", depress=(name == active))
            op.camera = name


CLASSES = (CONCERT_OT_look_through, CONCERT_PT_cameras)


def register():
    bpy.types.Scene.concert_all_cameras = bpy.props.BoolProperty(
        name="All cameras", default=False, description="Also list the cameras of players who are not in this piece")
    for c in CLASSES:
        if hasattr(bpy.types, c.__name__):
            bpy.utils.unregister_class(getattr(bpy.types, c.__name__))
        bpy.utils.register_class(c)


def embed():
    """Keep this script in the open .blend as a text block that registers itself when the file is opened."""
    path = globals().get("__file__", "")
    src = open(path).read() if os.path.isfile(path) else None     # run from the text block itself: keep it
    txt = bpy.data.texts.get(TEXT_NAME) or bpy.data.texts.new(TEXT_NAME)
    if src:
        txt.clear()
        txt.write(src)
    txt.use_module = True
    return txt


if __name__ == "__main__":
    register()
    if "--embed" in sys.argv:
        embed()
        bpy.context.preferences.filepaths.save_version = 0
        bpy.ops.wm.save_mainfile()
        print(f"[cameras] panel embedded in {bpy.data.filepath}")
