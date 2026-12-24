# SPDX-License-Identifier: GPL-3.0-or-later
from .profile import comparison
import blf
import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from bpy_extras.view3d_utils import location_3d_to_region_2d

MINT = (0.32, 1.0, 0.7, 1)
GOLD = (1.0, 0.65, 0.22, 1)
WHITE = (0.94, 0.97, 1, 1)
GRID = (0.5, 0.68, 0.77, 0.38)


def draw(state, show_guides):
    ctx = bpy.context
    if not state.points or ctx.area.as_pointer() != state.area or not ctx.window_manager.stage_nav.overlay:
        return
    region = ctx.region
    ui = ctx.preferences.system.ui_scale
    available = region.width - sum(r.width for r in ctx.area.regions if r.type in {'UI', 'TOOLS'} and r.width > 1)
    width = min(500 * ui, available - 48 * ui)
    if width < 240 * ui or region.height < 220 * ui:
        return
    x = 24 * ui + next(r.width for r in ctx.area.regions if r.type == 'TOOLS')
    y = 36 * ui
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')

    def paint(mode, vertices, color):
        if vertices:
            shader.bind()
            shader.uniform_float('color', color)
            batch_for_shader(shader, mode, {'pos': vertices}).draw(shader)

    def label(px, py, text, color=WHITE):
        blf.size(0, 12 * ui)
        blf.color(0, *color)
        blf.position(0, px, py, 0)
        blf.draw(0, text)

    def segments(points):
        return [v for a, b in zip(points, points[1:]) if a is not None and b is not None for v in (a, b)]

    old_blend = gpu.state.blend_get()
    gpu.state.blend_set('ALPHA')
    try:
        samples = state.points
        edges = state.corridor.at(state.distance) if show_guides else None
        colors = ((.32, .75, 1, 1), (1, .74, .16, 1), (.32, .75, 1, 1))
        if ctx.region_data.view_perspective != 'CAMERA':
            if edges:
                stations = state.corridor.stations
                start = stations.searchsorted(state.distance - 60)
                end = stations.searchsorted(state.distance + 60)
                for line, color in zip(state.lines, colors):
                    path = [location_3d_to_region_2d(region, ctx.region_data, p) for p in line[start:end]]
                    paint('LINES', segments(path), color)
            projected = [location_3d_to_region_2d(region, ctx.region_data, p) if p else None for p, _ in samples]
            paint('LINES', segments(projected), MINT)
        paint('TRI_FAN', [(x, y), (x+width, y), (x+width, y+162*ui), (x, y+162*ui)], (0.025, 0.05, 0.07, 0.93))
        label(x+12*ui, y+140*ui, f'{state.distance:,.1f} m    /    CROSS SECTION', MINT)
        rebuilt = comparison(ctx, state)
        heights = [p.z for p, _ in samples if p is not None]
        if not heights:
            label(x+12*ui, y+74*ui, 'No terrain hit within ±25 m')
            return
        heights.extend(z for d, z in rebuilt if abs(d) <= 6)
        center = samples[24][0]
        ref = center.z if center is not None else state.origin.z
        low = min(min(heights)-ref, -0.1)
        high = max(max(heights)-ref, 0.1)
        def px(i):
            return x+59*ui + (width-78*ui)*i/48
        def py(h):
            return y+44*ui + (h-low)/(high-low)*79*ui
        for level in (low, 0, high):
            paint('LINES', [(px(0), py(level)), (px(48), py(level))], GRID)
            if level or (py(high)-py(0) > 12*ui and py(0)-py(low) > 12*ui):
                label(x+8*ui, py(level)-4*ui, f'{level:+.2f}')
        paint('LINES', [(px(24), py(low)), (px(24), py(high))], WHITE)
        if edges:
            for offset, color in zip(edges, colors):
                pos = px(24 + offset * 4)
                paint('LINES', [(pos, py(low)), (pos, py(high))], color)
            index = min(state.corridor.stations.searchsorted(state.distance), len(state.corridor.stations)-1)
            if state.corridor.review[index]:
                label(x+width-78*ui, y+140*ui, 'REVIEW', GOLD)
        profile = [(px(i), py(p.z-ref)) if p is not None else None for i, (p, _) in enumerate(samples)]
        paint('LINES', segments(profile), MINT)
        if rebuilt:
            pink = (1., .38, .64, 1.)
            trace = [(px(24 + d*4), py(z-ref)) if abs(d) <= 6 else None for d, z in rebuilt]
            paint('LINES', segments(trace), pink)
            if width > 380 * ui:
                label(x+237*ui, y+140*ui, 'REBUILT', pink)
        bars = [(px(i), y+(28+12*f)*ui) for i, (_, value) in enumerate(samples) if value is not None for f in (0, value)]
        paint('LINES', bars, GOLD)
        if bars:
            label(x+9*ui, y+26*ui, 'mix R', GOLD)
        for i in (0, 12, 24, 36, 48):
            label(px(i)-10*ui, y+8*ui, f'{(i-24)//4:+d} m')
    finally:
        gpu.state.blend_set(old_blend)
