# Android 端

[返回项目说明](../README.md) · [查看源码复用与声明](../NOTICE.md)

手机支持本机离线任务、分组留言，以及连接电脑查看共享任务与执行关系。新增共享任务、修改状态和留言需要电脑端开启写入。本机条目可手动预填为一份新的共享任务，原件和本机留言保留在手机。

连接在前台时每 3 秒查询一次事件序号，变化时才重新读取。应用进程退出会清除配对凭证。只支持电脑生成的临时 HTTPS 链接、Tailscale HTTPS 私网或经 ADB 反向端口转发的本机地址。扫码在设备上解码。

## 开发

使用 Flutter 3.50.4、JDK 17 和 Android SDK 36。运行 `flutter pub get`、`flutter analyze`、`flutter test`。公开构建限 ARM64。发行版需要自己的签名，请参看根目录构建说明。

根目录的 LICENSE 和 NOTICE.md 也作为应用内资源发布。改动声明后将它们同步到 assets 目录。
