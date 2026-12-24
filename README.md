# Rally Stage Tools

Stage Navigator is a Blender 5.3+ extension for rally stage editing. Navigate by distance, inspect terrain cross-sections, follow an animated camera path and generate editable road-edge and centerline guides.

## Install and update

1. Allow online access in Blender preferences. If you installed Stage Navigator from a ZIP, uninstall that copy first.
2. In **Edit → Preferences → Get Extensions**, open **Repositories → Add Remote Repository**.
3. Paste `https://aaronfang.github.io/rally-stage-tools/index.json`, enable **Check for Updates on Startup**, and click **Create**.
4. Search for **Stage Navigator** and click **Install**. Use **Update** here for future releases.

## 使用

在 Blender 5.3 或更新版本中允许联网。若曾通过 ZIP 安装 Stage Navigator，请先卸载旧副本。在偏好设置的「获取扩展」中添加上方远程仓库地址，开启启动时检查更新，再搜索 Stage Navigator 安装。

打开 3D 视图，按 **N → Stage**。选择米制工程中的开放 Bézier 参考线、地形网格和可选的 Follow Path 动画相机，点击「载入参考线」。里程从曲线首点计算，视频时间按 30 fps 显示。修改参考线或关键帧后请重新载入。

「分析区间并预览」结合地形横坡与可选的 `mix` 顶点色估算道路边界。每次分析 2–1000 米。核对预览后，点击「新建独立道路引导线」生成一组可编辑曲线。每次生成都会新建集合。

## Release

Update `version` in `tools/stage_navigator/blender_manifest.toml`. From the repository root, run `python3 tools/build_stage_repository.py --blender /path/to/blender` with Python 3.11+ and Blender 5.3+. Commit the source, versioned archive and updated index together. GitHub Pages serves `docs/` on `main`.

GPL-3.0-or-later. See [LICENSE](LICENSE).

## 道路重建（0.3.0）

1. 在 Stage 面板分析一个区间，核对路缘后点击「新建独立道路引导线」。已有 0.2.0 生成的集合也可以直接选用。
2. 编辑三条 Bézier 曲线时保留对应的控制点数量和顺序。中心线控制平面位置和高程，左右线决定横向范围。横坡从中心附近的地形采样。修正完毕后回到物体模式。
3. 在「道路重建」选择引导线集合与原始地形。默认沿用左右线的宽度，也可以固定路宽。两侧分别设置路肩、沟渠和上坡切角。切坡高度取决于外围地形，角度受可用空间限制。
4. 点击「新建道路网格」。每次操作新建一个独立对象，可撤销。选中新生成的网格后按小键盘 `/` 单独查看。保持原始地形为导航采样对象，横断面中的绿色为原地形，粉色为选中的重建结果。对照使用原始网格行序，适用于保留生成拓扑的对象。

生成结果包含 RoadUV、点属性 stage_s 和 stage_d（米），以及面属性 is_road、is_shoulder、is_bank 和启用沟渠时的 is_ditch。外沿采样原始地形，网格留有开放边界。试验网格与原地形重叠，正式导出前需处理地形接缝、赋予材质并单独验证碰撞。
