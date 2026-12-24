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
