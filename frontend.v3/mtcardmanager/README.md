# MtCardManager 界面主题

`base.css` 包含插件的基础样式，`theme.css` 在其上应用 MoviePilot 玻璃拟态主题。弹窗挂载在插件容器之外，其样式也必须限定到本插件的弹窗，避免影响主程序或其他插件。

在仓库根目录运行 `node frontend.v3/mtcardmanager/build-theme.cjs`，生成插件联邦入口使用的 `dist/assets/Workbench-eMOfdwFg.css`。这只构建主题样式；现有 Workbench 的 Vue 联邦组件继续使用原有构建产物，不会替换交互逻辑。

运行 `python -m pytest tests/test_mtcard_theme.py -q` 可检查生成文件一致性和选择器作用域。
