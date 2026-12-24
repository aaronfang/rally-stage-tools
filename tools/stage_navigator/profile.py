# SPDX-License-Identifier: GPL-3.0-or-later
"""Build an independent road strip from corresponding Bézier guide stations."""
import math

import bpy
import numpy as np
from bpy.props import BoolProperty, FloatProperty
from mathutils import Vector
from mathutils.geometry import interpolate_bezier


class Side(bpy.types.PropertyGroup):
    shoulder: FloatProperty(name='路肩宽 (m)', default=.35, min=.1, max=2)
    ditch: BoolProperty(name='排水沟', default=True)
    width: FloatProperty(name='沟宽 (m)', default=.55, min=.2, max=2)
    depth: FloatProperty(name='沟深 (m)', default=.16, min=.02, max=.8)
    angle: FloatProperty(name='切坡角度 (°)', default=72, min=15, max=88,
                         description='上坡面相对水平面的目标角度，受可用空间限制')


def guide_points(collection, role):
    matches = [o for o in collection.objects if o.get('stage_role', o.name.split('.')[0]) == 'ROAD_' + role]
    if len(matches) != 1:
        raise ValueError(f'引导线集合应包含一条 ROAD_{role}')
    obj = matches[0]
    if obj.type != 'CURVE' or obj.mode != 'OBJECT' or len(obj.data.splines) != 1:
        raise ValueError(f'{obj.name} 需要物体模式下的单条曲线')
    spline = obj.data.splines[0]
    if spline.type != 'BEZIER' or spline.use_cyclic_u or len(spline.bezier_points) < 2:
        raise ValueError(f'{obj.name} 需要开放的 Bézier 曲线')
    points = list(spline.bezier_points)
    samples = []
    for a, b in zip(points, points[1:]):
        samples.extend(interpolate_bezier(a.co, a.handle_right, b.handle_left, b.co, 3)[:-1])
    samples.append(points[-1].co)
    return np.array([obj.matrix_world @ p for p in samples])


def smooth(values, radius):
    # Linear extrapolation keeps a steady grade at the ends of the strip.
    weights = np.arange(1, radius + 2, dtype=float)
    weights = np.r_[weights, weights[-2::-1]]
    padded = np.pad(values, radius, mode='reflect', reflect_type='odd')
    return np.convolve(padded, weights / weights.sum(), mode='valid')


def ground_sampler(obj, graph, center, direction, stations):
    terrain = obj.evaluated_get(graph)
    world = terrain.matrix_world
    inverse = world.inverted()
    down = inverse.to_3x3() @ Vector((0, 0, -1))

    def sample(distance):
        xy = center[:, :2] + direction * np.broadcast_to(distance, len(center))[:, None]
        result = np.empty(len(center))
        for i, (x, y) in enumerate(xy):
            start = inverse @ Vector((x, y, center[i, 2] + 25))
            hit, point, _, _ = terrain.ray_cast(start, down, distance=50 * down.length)
            if not hit:
                raise ValueError(f'{stations[i]:.1f} m 未命中地形，请检查引导线和地形覆盖')
            result[i] = (world @ point).z
        return result
    return sample


def side_profile(side, sign, edge, edge_z, sample):
    shoulder = edge + side.shoulder
    lip = edge_z - side.shoulder * .04
    columns = [(shoulder, lip, 'Shoulder')]
    foot = shoulder
    if side.ditch:
        bottom = lip - side.depth
        columns.extend([(shoulder + side.width * .4, bottom, 'Ditch'),
                        (shoulder + side.width * .6, bottom, 'Ditch')])
        foot = shoulder + side.width
        columns.append((foot, lip, 'Ditch'))
    # Match the source at the outside boundary. Sharpen uphill cuttings only.
    anchor = np.maximum(foot + 1.5, 5.75)
    outer_z = sample(sign * anchor)
    rise = smooth(outer_z - lip, 3)
    run = np.clip(rise / math.tan(math.radians(side.angle)), .08, (anchor - foot) * .8)
    blend = np.clip((rise - .1) / .5, 0, 1)
    crest = foot + blend * run + (1 - blend) * (anchor - foot) * .5
    crest_z = lip + rise * (.5 + .5 * blend)
    columns.extend([(crest, crest_z, 'Bank'), (anchor, outer_z, 'Bank')])
    return [(sign * d, z, role) for d, z, role in columns]


def geometry(context, opts, guides, terrain):
    start, end = guides.get('station_start'), guides.get('station_end')
    if start is None or end is None or not 0 < end - start <= 1000:
        raise ValueError('请选择由 Stage Navigator 生成的引导线集合')
    left, center, right = [guide_points(guides, role) for role in ('Left', 'Centerline', 'Right')]
    if not len(left) == len(center) == len(right) == 2 * math.ceil(end - start) + 1:
        raise ValueError('三条线需要保留原始控制点数量，请移动控制点而不增删')
    stations = np.linspace(start, end, len(center))
    # Preserve the survey transect orientation even where the center is offset.
    axis = right[:, :2] - left[:, :2]
    direction = np.column_stack([smooth(col, 5) for col in axis.T])
    length = np.linalg.norm(direction, axis=1)
    if np.min(length) < .5:
        raise ValueError('左右引导线重合或反向')
    direction /= length[:, None]
    widths = []
    for sign, edge in ((-1, left), (1, right)):
        offset = sign * ((edge[:, :2] - center[:, :2]) * direction).sum(axis=1)
        if np.min(offset) < .35:
            raise ValueError(f'{stations[offset.argmin()]:.1f} m 中心线过于接近或越过路缘')
        widths.append(offset)
    if opts.fixed_width:
        widths = [np.full(len(center), opts.target_width / 2)] * 2
    sample = ground_sampler(terrain, context.evaluated_depsgraph_get(), center, direction, stations)
    # Estimate crossfall inside the lane so a rounded bank cannot raise the road edge.
    span = np.minimum(1., np.minimum(*widths) * .8)
    slope = smooth(np.clip((sample(span) - sample(-span)) / (2 * span), -.18, .18), 4)
    z = center[:, 2]
    z = z + opts.smoothing * (smooth(z, 4) - z)
    road = []
    for j in range(-6, 7):
        distance = widths[int(j > 0)] * (j / 6)
        road.append((distance, z + distance * slope, 'Road'))
    lhs = side_profile(opts.left, -1, widths[0], road[0][1], sample)
    rhs = side_profile(opts.right, 1, widths[1], road[-1][1], sample)
    columns = lhs[::-1] + road + rhs
    roles = [c[2] for c in lhs[::-1]] + ['Road'] * 12 + [c[2] for c in rhs]
    d = np.column_stack([c[0] for c in columns])
    xy = center[:, None, :2] + d[:, :, None] * direction[:, None, :]
    vertices = np.dstack((xy, np.column_stack([c[1] for c in columns])))
    # Reject folds on either diagonal, including the inner bank of a hairpin.
    across = np.diff(xy, axis=1)
    along = np.diff(xy, axis=0)
    for side in (across[:-1], across[1:]):
        for tangent in (along[:, :-1], along[:, 1:]):
            area = side[:, :, 0] * tangent[:, :, 1] - side[:, :, 1] * tangent[:, :, 0]
            if (area <= 1e-6).any():
                i = np.where(area <= 1e-6)[0][0]
                raise ValueError(f'{stations[i]:.1f} m 断面交叉，请调整引导线或缩小路宽')
    return vertices, d, stations, roles


def build_mesh(mesh, vertices, offsets, stations, roles):
    rows, cols = offsets.shape
    ids = np.arange(rows * cols).reshape(rows, cols)
    faces = np.stack((ids[:-1, :-1], ids[:-1, 1:], ids[1:, 1:], ids[1:, :-1]), axis=-1).reshape(-1, 4)
    mesh.from_pydata(vertices.reshape(-1, 3).tolist(), [], faces.tolist())
    mesh.update()
    for name, values in [('stage_s', np.repeat(stations, cols)), ('stage_d', offsets.ravel())]:
        mesh.attributes.new(name, 'FLOAT', 'POINT').data.foreach_set('value', values.astype('f'))
    # One UV tile per four metres, measured over the actual cross-section.
    arc = np.linalg.norm(np.diff(vertices, axis=1), axis=2).cumsum(axis=1)
    arc = np.column_stack((np.zeros(rows), arc))
    arc -= arc[:, [np.argmin(abs(offsets[0]))]]
    uv = np.column_stack((arc.ravel(), np.repeat(stations - stations[0], cols))) / 4
    mesh.uv_layers.new(name='RoadUV').uv.foreach_set('vector', uv[faces].astype('f').ravel())
    for role in dict.fromkeys(roles):
        mask = np.tile(np.array(roles) == role, rows - 1)
        mesh.attributes.new('is_' + role.lower(), 'BOOLEAN', 'FACE').data.foreach_set('value', mask)
    mesh.update()


class BuildProfile(bpy.types.Operator):
    bl_idname = 'stage_nav.build_profile'
    bl_label = '新建道路网格'
    bl_description = '使用引导线和地形新建独立网格，每次生成保留上一版'
    bl_options = {'UNDO'}

    def execute(self, context):
        opts = context.window_manager.stage_nav
        guides = bpy.data.collections.get(opts.guides)
        terrain = context.scene.objects.get(opts.terrain)
        if not guides or not terrain or terrain.type != 'MESH' or context.mode != 'OBJECT':
            self.report({'WARNING'}, '请在物体模式下选择引导线集合和地形网格')
            return {'CANCELLED'}
        try:
            result = geometry(context, opts, guides, terrain)
        except (ValueError, RuntimeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        stations = result[2]
        name = f'Road Profile {stations[0]:g}-{stations[-1]:g} m'
        mesh = bpy.data.meshes.new(name)
        obj = None
        try:
            build_mesh(mesh, *result)
            obj = bpy.data.objects.new(name, mesh)
            obj['profile_columns'] = result[0].shape[1]
            obj['station_start'] = float(stations[0])
            obj['station_end'] = float(stations[-1])
            obj['guides'] = guides.name
            obj['source'] = terrain.name
            obj['smoothing'] = opts.smoothing
            obj['width_override'] = opts.target_width if opts.fixed_width else 0.
            for key in ('left', 'right'):
                side = getattr(opts, key)
                obj[key] = {k: getattr(side, k) for k in ('shoulder', 'ditch', 'width', 'depth', 'angle')}
            context.scene.collection.objects.link(obj)
            opts.compare = obj.name
        except Exception:
            if obj:
                bpy.data.objects.remove(obj, do_unlink=True)
            bpy.data.meshes.remove(mesh)
            raise
        self.report({'INFO'}, f'已生成 {obj.name}，选中后按小键盘 / 单独查看')
        return {'FINISHED'}


class ProfilePanel(bpy.types.Panel):
    bl_idname = 'VIEW3D_PT_stage_profile'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Stage'
    bl_label = '道路重建 · 试验网格'

    def draw(self, context):
        layout = self.layout
        opts = context.window_manager.stage_nav
        layout.prop_search(opts, 'guides', bpy.data, 'collections')
        layout.prop_search(opts, 'terrain', context.scene, 'objects')
        layout.prop(opts, 'fixed_width')
        if opts.fixed_width:
            layout.prop(opts, 'target_width')
        layout.prop(opts, 'smoothing', slider=True)
        for title, side in [('左侧', opts.left), ('右侧', opts.right)]:
            box = layout.box()
            box.label(text=title)
            box.prop(side, 'shoulder')
            box.prop(side, 'angle')
            box.prop(side, 'ditch')
            if side.ditch:
                box.prop(side, 'width')
                box.prop(side, 'depth')
        layout.operator(BuildProfile.bl_idname, icon='MESH_GRID')
        layout.prop_search(opts, 'compare', context.scene, 'objects')


def comparison(context, state):
    """Interpolate matching rows to preserve break lines narrower than the ray spacing."""
    opts = context.window_manager.stage_nav
    obj = context.scene.objects.get(opts.compare)
    if not obj or obj.type != 'MESH' or obj.get('source') != opts.terrain:
        return []
    cols = obj.get('profile_columns', 0)
    start, end = obj.get('station_start', 0), obj.get('station_end', 0)
    if not cols or not start <= state.distance <= end or end <= start:
        return []
    rows = 2 * math.ceil(end - start) + 1
    vertices = obj.data.vertices
    if len(vertices) != rows * cols:
        return []
    t = (state.distance - start) / (end - start) * (rows - 1)
    row = min(int(t), rows - 2)
    origin, _, right = state.route.axes(state.distance)
    points = []
    for i in range(row * cols, (row + 1) * cols):
        point = obj.matrix_world @ vertices[i].co.lerp(vertices[i + cols].co, t - row)
        points.append(((point - origin).dot(right), point.z))
    return points
