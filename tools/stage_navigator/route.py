# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np
from bpy_extras.anim_utils import action_get_channelbag_for_slot
from mathutils import Vector
from mathutils.geometry import interpolate_bezier, barycentric_transform


def animation(owner, path):
    data = owner.animation_data
    if not data or not data.action or data.drivers or data.nla_tracks:
        raise ValueError(f'{owner.name} 需要直接绑定的动画')
    bag = action_get_channelbag_for_slot(data.action, data.action_slot)
    curve = bag.fcurves.find(path) if bag else None
    if not curve or curve.mute:
        raise ValueError(f'找不到有效动画 {path}')
    return curve


class Route:
    def __init__(self, path):
        if path.type != 'CURVE' or len(path.data.splines) != 1:
            raise ValueError('请选择单条 Bézier 曲线')
        spline = path.data.splines[0]
        points = list(spline.bezier_points)
        if len(points) < 2 or spline.use_cyclic_u or path.modifiers:
            raise ValueError('参考线需要无修改器的开放 Bézier 曲线')
        matrix = path.matrix_world
        scale = matrix.to_scale()
        if max(scale) - min(scale) > 0.0001:
            raise ValueError('参考线需要均匀缩放')
        # Follow Path advances by arc length on Blender’s tessellated path.
        vertices = []
        for a, b in zip(points, points[1:]):
            resolution = spline.resolution_u
            if a.handle_right_type == b.handle_left_type == 'VECTOR':
                resolution = 1
            segment = interpolate_bezier(a.co, a.handle_right, b.handle_left, b.co, resolution + 1)
            vertices.extend(matrix @ v for v in segment[:-1])
        vertices.append(matrix @ points[-1].co)
        xyz = np.asarray(vertices, dtype=float)
        lengths = np.linalg.norm(np.diff(xyz, axis=0), axis=1)
        keep = np.r_[True, lengths > 1e-7]
        self.xyz = xyz[keep]
        self.station = np.r_[0., lengths.cumsum()][keep]
        self.length = float(self.station[-1])
        if self.length < 1:
            raise ValueError('参考线过短')
        self.frames = None

    def bind(self, camera, path):
        if not camera:
            raise ValueError('未找到同步相机')
        follow = next((c for c in camera.constraints if c.type == 'FOLLOW_PATH' and c.target == path), None)
        if not follow or follow.mute or follow.use_fixed_location or follow.influence != 1:
            raise ValueError('相机需要指向参考线的 Follow Path 偏移动画')
        offset = animation(camera, follow.path_from_id('offset'))
        clock = animation(path.data, 'eval_time')
        start, end = map(round, offset.range())
        if not 0 < end - start < 500000:
            raise ValueError('相机偏移动画范围无效')
        # Read both F-curves without seeking the scene or changing a keyframe.
        frames = np.arange(start, end + 1)
        times = np.array([clock.evaluate(int(f)) - offset.evaluate(int(f)) for f in frames])
        distances = times * self.length / path.data.path_duration
        valid = (distances >= 0) & (distances <= self.length)
        if not valid.any():
            raise ValueError('相机动画在参考线范围之外')
        self.frames, self.distances = frames[valid], distances[valid]
        self.first_frame = start
        self.coverage = float(self.distances.min()), float(self.distances.max())

    def frame_at(self, station, current):
        if self.frames is None or not self.coverage[0] <= station <= self.coverage[1]:
            return None
        # A pause or reversal may put multiple frames at the same station.
        error = abs(self.distances - station)
        candidates = self.frames[error <= error.min() + 1e-6]
        return int(candidates[np.argmin(abs(candidates - current))])

    def distance_at(self, frame):
        if self.frames is None:
            return None
        i = self.frames.searchsorted(frame)
        if i < len(self.frames) and self.frames[i] == frame:
            return float(self.distances[i])
        return None

    def point(self, station):
        return Vector(tuple(np.interp(station, self.station, axis) for axis in self.xyz.T))

    def axes(self, station):
        heading = self.point(station + 1) - self.point(station - 1)
        heading.z = 0
        if heading.length < 1e-5:
            raise ValueError('当前位置无法确定道路方向')
        heading.normalize()
        return self.point(station), heading, Vector((heading.y, -heading.x, 0))


def cross_section(terrain, origin, right, depsgraph):
    if terrain.type != 'MESH' or terrain.mode != 'OBJECT':
        raise ValueError('请将地形切回物体模式后刷新')
    obj = terrain.evaluated_get(depsgraph)
    matrix = obj.matrix_world
    inverse = matrix.inverted()
    down = inverse.to_3x3() @ Vector((0, 0, -1))
    mesh = obj.data
    colors = mesh.color_attributes.get('mix')
    points = []
    for step in range(-24, 25):
        start = origin + right * (step / 4) + Vector((0, 0, 25))
        hit, local, _, face = obj.ray_cast(inverse @ start, down, distance=50 * down.length)
        if not hit:
            points.append((None, None))
            continue
        weight = None
        if colors and 0 <= face < len(mesh.polygons):
            poly = mesh.polygons[face]
            if poly.loop_total == 3:
                coords = [mesh.vertices[i].co for i in poly.vertices]
                indices = poly.loop_indices if colors.domain == 'CORNER' else poly.vertices
                values = [Vector((colors.data[i].color_srgb[0], 0, 0)) for i in indices]
                weight = barycentric_transform(local, *coords, *values).x
        points.append((matrix @ local, weight))
    return points


def survey(route, terrain, depsgraph, start, end, width):
    from .guides import infer
    if not 0 <= start < end <= route.length + .01 or end - start < 2:
        raise ValueError('请在参考线范围内选择至少 2 米的区间')
    if end - start > 1000:
        raise ValueError('交互分析每次最多 1000 米，请分段预览')
    stations = np.linspace(start, end, int(np.ceil(end - start)) + 1)
    heights = np.empty((len(stations), 49))
    paint = np.zeros_like(heights)
    axes = []
    for i, station in enumerate(stations):
        origin, _, right = route.axes(station)
        axes.append((origin, right))
        samples = cross_section(terrain, origin, right, depsgraph)
        for j, (point, weight) in enumerate(samples):
            heights[i, j] = point.z if point is not None else np.nan
            paint[i, j] = weight or 0
    corridor = infer(stations, heights, paint, width)
    lines = [[], [], []]
    lateral = np.linspace(-6, 6, 49)
    for (origin, right), row, offsets in zip(axes, heights, corridor.offsets):
        for line, offset in zip(lines, offsets):
            position = origin + right * float(offset)
            position.z = np.interp(offset, lateral, row)
            line.append(position)
    return corridor, lines
