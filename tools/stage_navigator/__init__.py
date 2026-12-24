# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
import tomllib

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from mathutils import Vector
from .route import Route, cross_section, survey
from . import overlay, profile

with Path(__file__).with_name('blender_manifest.toml').open('rb') as manifest:
    VERSION = tomllib.load(manifest)['version']


class Session:
    corridor = None
    lines = None
    survey_key = None
    route = None
    area = None
    points = None
    message = ''
    following = False
    last_frame = None
    source = None


session = Session()
draw_handle = None


def settings(context):
    return context.window_manager.stage_nav


def source(context):
    opts = settings(context)
    return (context.scene.as_pointer(), opts.path, opts.camera, opts.terrain)


@persistent
def clear(*_):
    global session
    session = Session()


class StageSettings(bpy.types.PropertyGroup):
    compare: StringProperty(name='粉色对照网格')
    guides: StringProperty(name='引导线集合')
    fixed_width: BoolProperty(name='固定路宽（默认跟随左右引导线）')
    target_width: FloatProperty(name='路宽 (m)', min=2, max=9, default=5)
    smoothing: FloatProperty(name='纵向平滑', default=.65, min=0, max=1, subtype='FACTOR')
    left: PointerProperty(type=profile.Side)
    right: PointerProperty(type=profile.Side)
    start: FloatProperty(name='从 (m)', default=13200, min=0, precision=1)
    end: FloatProperty(name='到 (m)', default=13800, min=0, precision=1)
    width: FloatProperty(name='参考路宽 (m)', default=5, min=3, max=8, precision=2)
    path: StringProperty(name='参考线', default='driveline_sete_cidades')
    camera: StringProperty(name='同步相机', default='Camera_tmp')
    terrain: StringProperty(name='地形', default='track_near')
    distance: FloatProperty(name='里程 (m)', min=0, precision=1, step=50, default=13500)
    sync: BoolProperty(name='定位时同步时间轴', default=True)
    focus: BoolProperty(name='定位时移动视口', default=True, description='相机视图保持原机位')
    overlay: BoolProperty(name='显示横断面和 mix', default=True)
    zoom: FloatProperty(name='观察距离 (m)', default=16, min=3, max=200)
    frame: IntProperty(name='视频帧', min=1, default=1)


def initialize(context):
    clear()
    opts = settings(context)
    objects = context.scene.objects
    path = objects.get(opts.path)
    if not path or not objects.get(opts.terrain):
        raise ValueError('检查参考线与地形对象名称')
    if abs(context.scene.unit_settings.scale_length - 1) > 1e-6:
        raise ValueError('目前支持 1 Blender 单位 = 1 米的工程')
    route = Route(path)
    try:
        route.bind(objects.get(opts.camera), path)
    except ValueError as error:
        session.message = str(error)
    session.route = route
    session.source = source(context)
    station = route.distance_at(context.scene.frame_current)
    if station is not None:
        opts.distance = station


def show(context, station):
    opts = settings(context)
    area = context.area
    terrain = context.scene.objects.get(opts.terrain)
    if not terrain:
        raise ValueError('找不到地形，请重新载入')
    origin, forward, right = session.route.axes(station)
    points = cross_section(terrain, origin, right, context.evaluated_depsgraph_get())
    session.origin = origin
    session.distance = station
    session.points = points
    session.area = area.as_pointer()
    session.last_frame = context.scene.frame_current
    opts.distance = station
    opts.frame = max(1, context.scene.frame_current)
    space = area.spaces.active
    view = space.region_3d
    if opts.focus and view.view_perspective != 'CAMERA' and not space.lock_object and not space.lock_cursor:
        view.view_location = points[24][0] or origin
        view.view_rotation = (forward - Vector((0, 0, 0.85))).to_track_quat('-Z', 'Y')
        view.view_distance = opts.zoom
    area.tag_redraw()


def from_frame(context):
    station = session.route.distance_at(context.scene.frame_current)
    if station is None:
        session.points = None
        raise ValueError('当前帧超出参考动画覆盖范围')
    show(context, station)


def survey_key(context):
    opts = settings(context)
    return (source(context), opts.start, opts.end, opts.width)


class MakeGuides(bpy.types.Operator):
    bl_idname = 'stage_nav.make_guides'
    bl_label = '新建独立道路引导线'
    bl_description = '从当前预览新建左缘、中心、右缘三条曲线。重复执行会新建一组'
    bl_options = {'UNDO'}

    def execute(self, context):
        if not session.lines or session.survey_key != survey_key(context):
            self.report({'WARNING'}, '请先分析当前区间')
            return {'CANCELLED'}
        opts = settings(context)
        name = f'Road Guides {opts.start:g}-{opts.end:g} m'
        collection = bpy.data.collections.new(name)
        objects = []
        curves = []
        try:
            collection.hide_render = True
            collection['reference'] = opts.path
            collection['station_start'] = opts.start
            collection['station_end'] = opts.end
            collection['review_stations'] = session.corridor.stations[session.corridor.review].tolist() or 'none'
            for role, line in zip(('Left', 'Centerline', 'Right'), session.lines):
                curve = bpy.data.curves.new(f'ROAD_{role}', 'CURVE')
                curves.append(curve)
                curve.dimensions = '3D'
                spline = curve.splines.new('BEZIER')
                spline.bezier_points.add(len(line) - 1)
                for point, position in zip(spline.bezier_points, line):
                    point.co = position
                    point.handle_left_type = point.handle_right_type = 'AUTO'
                obj = bpy.data.objects.new(curve.name, curve)
                objects.append(obj)
                obj['stage_role'] = f'ROAD_{role}'
                obj.show_in_front = True
                collection.objects.link(obj)
            context.scene.collection.children.link(collection)
            opts.guides = collection.name
        except Exception:
            for obj in objects:
                bpy.data.objects.remove(obj, do_unlink=True)
            for curve in curves:
                bpy.data.curves.remove(curve)
            bpy.data.collections.remove(collection)
            raise
        self.report({'INFO'}, f'已创建 {collection.name}')
        return {'FINISHED'}


def follow():
    if not session.following:
        return None
    ctx = bpy.context
    for window in ctx.window_manager.windows:
        for area in window.screen.areas:
            if area.as_pointer() != session.area or area.type != 'VIEW_3D':
                continue
            with ctx.temp_override(window=window, area=area):
                if source(ctx) != session.source:
                    clear()
                    return None
                if ctx.scene.frame_current != session.last_frame:
                    try:
                        from_frame(ctx)
                    except (ValueError, RuntimeError, ReferenceError) as error:
                        session.message = str(error)
                        session.following = False
                        area.tag_redraw()
                        return None
            return 0.1
    clear()
    return None


class Navigate(bpy.types.Operator):
    bl_idname = 'stage_nav.navigate'
    bl_label = '赛段定位'
    bl_options = {'INTERNAL'}
    action: StringProperty(default='GO')
    step: FloatProperty()

    def execute(self, context):
        if not context.area or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}
        opts = settings(context)
        scene = context.scene
        try:
            if self.action == 'RESET':
                clear()
                context.area.tag_redraw()
                return {'FINISHED'}
            if self.action == 'LOAD':
                initialize(context)
            elif not session.route or source(context) != session.source:
                raise ValueError('请先载入参考线')
            route = session.route
            if route.frames is not None:
                session.message = ''
            if self.action == 'SURVEY':
                session.survey_key = None
                session.lines = None
                session.corridor = None
                terrain = scene.objects.get(opts.terrain)
                if not terrain:
                    raise ValueError('找不到地形')
                session.corridor, session.lines = survey(
                    route, terrain, context.evaluated_depsgraph_get(), opts.start, opts.end, opts.width)
                session.survey_key = survey_key(context)
                opts.overlay = True
                if not opts.start <= opts.distance <= opts.end:
                    opts.distance = (opts.start + opts.end) / 2
            if self.action == 'FOLLOW':
                if session.following:
                    session.following = False
                    return {'FINISHED'}
                from_frame(context)
                session.following = True
                if not bpy.app.timers.is_registered(follow):
                    bpy.app.timers.register(follow)
            elif self.action in {'READ', 'FRAME'}:
                if self.action == 'FRAME':
                    if route.distance_at(opts.frame) is None:
                        raise ValueError('输入帧超出动画范围')
                    scene.frame_set(opts.frame)
                from_frame(context)
            else:
                station = min(route.length, max(0, opts.distance + self.step))
                if self.action == 'ISSUE':
                    if session.survey_key != survey_key(context):
                        raise ValueError('请重新分析区间')
                    issues = session.corridor.issues()
                    if not len(issues):
                        return {'CANCELLED'}
                    station = float(issues[issues.searchsorted(opts.distance + .01) % len(issues)])
                if self.action != 'LOAD' and opts.sync and route.frames is not None:
                    frame = route.frame_at(station, scene.frame_current)
                    if frame is None:
                        session.message = '超出视频覆盖，仅定位地形'
                    elif frame != scene.frame_current:
                        scene.frame_set(frame)
                show(context, station)
        except (ValueError, RuntimeError, ReferenceError) as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


def button(layout, text, action='GO', step=0):
    op = layout.operator(Navigate.bl_idname, text=text)
    op.action = action
    op.step = step


class StagePanel(bpy.types.Panel):
    bl_idname = 'VIEW3D_PT_stage_navigator'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Stage'
    bl_label = f'赛段导航 · {VERSION}'

    def draw(self, context):
        layout = self.layout
        opts = settings(context)
        route = session.route if session.source == source(context) else None
        for prop in ('path', 'terrain', 'camera'):
            layout.prop_search(opts, prop, context.scene, 'objects')
        row = layout.row(align=True)
        button(row, '重新载入' if route else '载入参考线', 'LOAD')
        if not route:
            return
        button(row, '关闭', 'RESET')
        layout.label(text=f'参考线  {route.length:,.1f} m')
        layout.prop(opts, 'distance')
        button(layout, '定位里程')
        row = layout.row(align=True)
        for step in (-10, -0.5, 0.5, 10):
            button(row, f'{step:+g}', step=step)
        layout.prop(opts, 'overlay')
        layout.prop(opts, 'focus')
        if opts.focus:
            layout.prop(opts, 'zoom')
        box = layout.box()
        box.label(text='道路边界 · 预估')
        row = box.row(align=True)
        row.prop(opts, 'start')
        row.prop(opts, 'end')
        box.prop(opts, 'width')
        button(box, '分析区间并预览', 'SURVEY')
        if session.survey_key == survey_key(context):
            corridor = session.corridor
            edges = corridor.at(session.distance)
            if edges:
                left, center, right = edges
                box.label(text=f'宽 {right-left:.2f} m  ·  中心偏移 {center:+.2f} m')
            if corridor.review.any():
                button(box, f'下一处待核对（{len(corridor.issues())} 段）', 'ISSUE')
            box.operator(MakeGuides.bl_idname)
        if route.frames is not None:
            box = layout.box()
            box.label(text='Onboard  ·  参考路径')
            box.label(text=f'{route.coverage[0]:,.1f} – {route.coverage[1]:,.1f} m')
            box.prop(opts, 'sync')
            row = box.row(align=True)
            row.prop(opts, 'frame', text='帧')
            button(row, '跳转', 'FRAME')
            button(box, '读取当前时间轴位置', 'READ')
            button(box, '停止跟随' if session.following else '跟随时间轴', 'FOLLOW')
            frame = context.scene.frame_current
            station = route.distance_at(frame)
            if station is not None:
                # Sete Cidades source footage is 30 fps, even in a 24 fps scene.
                seconds = (frame - route.first_frame) / 30
                box.label(text=f'F{frame}   {int(seconds//60):02}:{seconds%60:05.2f}  ·  {station:,.1f} m')
        if session.message:
            layout.label(text=session.message, icon='INFO')


def draw_profile():
    if session.points and session.source == source(bpy.context):
        overlay.draw(session, session.survey_key == survey_key(bpy.context))


classes = (profile.Side, StageSettings, Navigate, MakeGuides, profile.BuildProfile, StagePanel, profile.ProfilePanel)
handlers = (bpy.app.handlers.load_pre, bpy.app.handlers.undo_pre, bpy.app.handlers.redo_pre)


def register():
    global draw_handle
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.stage_nav = PointerProperty(type=StageSettings)
    for handlers_list in handlers:
        handlers_list.append(clear)
    draw_handle = bpy.types.SpaceView3D.draw_handler_add(draw_profile, (), 'WINDOW', 'POST_PIXEL')


def unregister():
    clear()
    if bpy.app.timers.is_registered(follow):
        bpy.app.timers.unregister(follow)
    bpy.types.SpaceView3D.draw_handler_remove(draw_handle, 'WINDOW')
    for handlers_list in handlers:
        handlers_list.remove(clear)
    del bpy.types.WindowManager.stage_nav
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
