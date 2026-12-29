# 个人工作台 · PersonalDesk 0.3.0

© 2026 PersonalDesk contributors. 本项目以 GNU Affero General Public License v3.0 only 发布。完整对应源代码和构建脚本见 https://github.com/Todd-Liu-sm/PersonalDesk/tree/v0.3.0 。本项目独立维护，未获得下列项目的官方背书。原始许可、原作者与署名继续有效。

## 直接使用的开源代码

- [Codeg](https://github.com/spacering-net/codeg/tree/b024e43d809c0af24e62f01bae46ef5826c7e6f0) · spacering-net/codeg 贡献者，Apache-2.0。桌面端 client/desk/vendor/codeg 中的 task-search.ts 来自 src/components/tasks，forge-source-items.ts、tasks-time-filter.ts、format-elapsed.ts、token-format.ts 来自 src/lib。2026-12-29 将类型、导入路径改为本地适配。搜索、活动时间窗、执行耗时与用量均使用这些函数。原许可在同目录 LICENSE。
- [DSH Go](https://github.com/ccch1mneyyy/dsh-Go/tree/8d197d8a9f0f77bdcaf953cc5c05e514425a1032) · ccch1mneyyy 与项目贡献者，AGPL-3.0。桌面端 client/desk/vendor/dsh-go/feed.mjs 来自 runtime/agent-host/lib/hive/feed.js，用于合并执行进度。Android 端 mobile/lib/vendor/dsh_go 中 hive_compose.dart、hive_layout.dart 源自 app/lib/ui/hive，format_units.dart 源自 app/lib/state。布局与数据适配分开，原文件保持上游实现。不含该项目保留权利的品牌、宠物或插画。
- [dsh-workbench](https://github.com/Guojing6/dsh-workbench/tree/8e08b1e6399597672a92d16ce5fa049b2d3f207d) · Copyright (c) 2026 Du Penglai，MIT。桌面端 client/desk/vendor/workbench 包含任务、记忆、日期和数据库实现，详见其中的 LICENSE 与 THIRD_PARTY_NOTICES.md。
- [ZXing Android Embedded](https://github.com/journeyapps/zxing-android-embedded) 4.3.0 · Journey Mobile, Inc. 与贡献者，以及 [ZXing](https://github.com/zxing/zxing) core 3.5.4 · ZXing authors，Apache-2.0。Android 端扫码解码在设备上执行。许可证在 mobile/assets/ZXING-LICENSE。

## 运行时

Windows ZIP 中的 LICENSE、LICENSES.chromium.html 为 Electron 与 Chromium 提供，LICENSE-AGPL.txt 为本项目许可。resources/app/NOTICES.txt 及 THIRD_PARTY.txt 随附组件声明。Android 菜单「关于与许可」展示本项目源码地址与依赖声明。各软件名称、服务商名称与商标归其各自权利人所有。
