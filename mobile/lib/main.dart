import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'desk.dart';
import 'detail.dart';
import 'common.dart';

const device = MethodChannel('personaldesk/device');

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  LicenseRegistry.addLicense(() async* {
    for (final item in ['NOTICE.md', 'LICENSE', 'ZXING-LICENSE']) {
      yield LicenseEntryWithLineBreaks([
        item.startsWith('ZXING') ? 'ZXing' : 'PersonalDesk',
      ], await rootBundle.loadString('assets/$item'));
    }
  });
  final path = await device.invokeMethod<String>('storage');
  final desk = Desk(PocketStore(File('$path/pocket-v1.json')));
  await desk.load();
  runApp(PersonalDesk(desk));
}

class PersonalDesk extends StatelessWidget {
  final Desk desk;
  const PersonalDesk(this.desk, {super.key});
  @override
  Widget build(BuildContext context) => MaterialApp(
    title: '个人工作台',
    debugShowCheckedModeBanner: false,
    theme: ThemeData(
      colorScheme: ColorScheme.fromSeed(
        seedColor: pine,
        primary: pine,
        surface: paper,
      ),
      scaffoldBackgroundColor: paper,
      dividerColor: line,
      appBarTheme: const AppBarTheme(
        backgroundColor: paper,
        foregroundColor: ink,
        surfaceTintColor: Colors.transparent,
        centerTitle: false,
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          minimumSize: const Size(44, 48),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(15),
          ),
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: Colors.white,
        border: OutlineInputBorder(
          borderSide: const BorderSide(color: line),
          borderRadius: BorderRadius.circular(14),
        ),
        enabledBorder: OutlineInputBorder(
          borderSide: const BorderSide(color: line),
          borderRadius: BorderRadius.circular(14),
        ),
      ),
      navigationBarTheme: const NavigationBarThemeData(
        backgroundColor: Colors.white,
        indicatorColor: mint,
        height: 68,
      ),
    ),
    home: Home(desk),
  );
}

class Home extends StatefulWidget {
  final Desk desk;
  const Home(this.desk, {super.key});
  @override
  State<Home> createState() => _HomeState();
}

class _HomeState extends State<Home> with WidgetsBindingObserver {
  Desk get desk => widget.desk;
  int tab = 0;
  String stage = '', query = '';
  Timer? _timer;
  final search = TextEditingController();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    desk.addListener(_changed);
    _resume();
  }

  void _changed() {
    if (mounted) setState(() {});
  }

  void _resume() {
    _timer?.cancel();
    _timer = Timer.periodic(const Duration(seconds: 3), (_) => desk.refresh());
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _timer?.cancel();
    if (state == AppLifecycleState.resumed) {
      _resume();
      desk.refresh(force: true);
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    search.dispose();
    desk.removeListener(_changed);
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  void switchTab(int n) {
    FocusScope.of(context).unfocus();
    setState(() {
      tab = n;
      query = stage = '';
      search.clear();
    });
    if (n == 1) desk.refresh(force: true);
  }

  Future<void> pair(bool scan) async {
    String? input;
    try {
      await device.invokeMethod<void>('private', true);
      if (scan) {
        input = await device.invokeMethod<String>('scan');
      } else {
        final clip = await Clipboard.getData(Clipboard.kTextPlain);
        input = clip?.text;
        if (input == null) throw const DeskFailure('剪贴板里没有配对链接');
      }
      if (!mounted || input == null) return;
      final pairing = Pairing.parse(input);
      final yes = await confirm(
        context,
        '连接到这台电脑？',
        '${pairing.endpoint.host}\n\n请核对电脑显示的地址。只有你在本次连接里主动创建的共享任务和留言会写入电脑。本机任务不会自动上传。',
        '连接',
      );
      if (!yes || !mounted) return;
      await desk.connect(NetworkTasks(pairing));
      if (mounted) switchTab(1);
    } on DeskFailure catch (e) {
      if (mounted) notice(context, e.message);
    } on PlatformException {
      if (mounted) notice(context, '无法打开相机或剪贴板，请检查权限');
    } catch (_) {
      if (mounted) notice(context, '配对不成功，请在电脑上重新开启连接');
    } finally {
      await device.invokeMethod<void>('private', false);
    }
  }

  Future<void> about() async {
    await showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('个人工作台  0.3.0'),
        content: const SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text('Android · ARM64\nAGPL-3.0-only\n'),
              Text('本机任务保存在应用私有目录。卸载会清除这些任务。共享任务以电脑端为准，配对链接仅在内存中使用。'),
              SizedBox(height: 14),
              Text('对应源码与构建说明', style: strong),
              SelectableText(
                'https://github.com/Todd-Liu-sm/PersonalDesk/tree/v0.3.0',
                style: TextStyle(color: pine),
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('返回'),
          ),
          TextButton(
            onPressed: () {
              Navigator.pop(ctx);
              showLicensePage(
                context: context,
                applicationName: '个人工作台',
                applicationVersion: '0.3.0',
              );
            },
            child: const Text('开源许可'),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final remote = tab == 1;
    final paired = desk.paired;
    final list = remote ? desk.shared : desk.local;
    final canAdd =
        tab != 2 &&
        !desk.busy &&
        (remote ? desk.connected && desk.write : !desk.damaged);
    return Scaffold(
      appBar: AppBar(
        titleSpacing: 20,
        title: const Row(
          children: [
            Icon(Icons.layers_rounded, size: 28, color: pine),
            SizedBox(width: 9),
            Text(
              '个人工作台',
              style: TextStyle(
                fontSize: 20,
                fontWeight: FontWeight.w700,
                letterSpacing: .4,
              ),
            ),
          ],
        ),
        actions: [
          if (paired && remote)
            IconButton(
              onPressed: () => desk.refresh(force: true),
              tooltip: '刷新',
              icon: const Icon(Icons.refresh_rounded),
            ),
          IconButton(
            onPressed: about,
            tooltip: '关于与许可',
            icon: const Icon(Icons.info_outline_rounded),
          ),
          const SizedBox(width: 5),
        ],
      ),
      body: SafeArea(
        top: false,
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 720),
            child: Column(
              children: [
                if (desk.busy) const LinearProgressIndicator(minHeight: 2),
                if (desk.error != null)
                  Container(
                    width: double.infinity,
                    color: const Color(0xffffe5d8),
                    padding: const EdgeInsets.symmetric(
                      horizontal: 20,
                      vertical: 10,
                    ),
                    child: Text(desk.error!),
                  ),
                Expanded(
                  child: tab == 2
                      ? connection()
                      : remote && !paired
                      ? pairHint()
                      : remote && !desk.connected
                      ? const Center(child: Text(reconnecting, style: sub))
                      : tasks(list, remote),
                ),
              ],
            ),
          ),
        ),
      ),
      floatingActionButton: canAdd
          ? FloatingActionButton.extended(
              // 断线重连时新旧按钮可能同时淡入淡出，不参与跨页面动画。
              heroTag: null,
              backgroundColor: pine,
              foregroundColor: Colors.white,
              elevation: 2,
              label: Text(remote ? '新建共享任务' : '新建任务'),
              icon: const Icon(Icons.add_rounded),
              onPressed: () async {
                final ok = await compose(context, desk, remote: remote);
                if (ok && mounted) switchTab(tab);
              },
            )
          : null,
      bottomNavigationBar: NavigationBar(
        selectedIndex: tab,
        onDestinationSelected: switchTab,
        destinations: const [
          NavigationDestination(
            icon: Icon(Icons.checklist_rounded),
            label: '本机',
          ),
          NavigationDestination(
            icon: Icon(Icons.hub_outlined),
            selectedIcon: Icon(Icons.hub_rounded),
            label: '共享任务',
          ),
          NavigationDestination(icon: Icon(Icons.devices_rounded), label: '连接'),
        ],
      ),
    );
  }

  Widget tasks(List<RowData> source, bool remote) {
    final list = List<RowData>.of(source);
    list.sort(
      (a, b) => (b['activityAt'] ?? b['revision'] ?? '').toString().compareTo(
        (a['activityAt'] ?? a['revision'] ?? '').toString(),
      ),
    );
    final visible = list.where((t) {
      if (stage.isNotEmpty && stage != t['status']) return false;
      final text = [
        t['title'],
        t['description'],
        t['source'],
        who(t['source']),
        t['priority'],
        t['id'],
      ].join(' ').toLowerCase();
      return query
          .toLowerCase()
          .split(RegExp(r'\s+'))
          .every(
            (q) => RegExp(r'^#\d+$').hasMatch(q)
                ? q == '#${t["number"]}'
                : text.contains(q),
          );
    }).toList();
    final done = source.where((e) => e['status'] == 'done').length;
    final ongoing = source.where((e) => e['status'] == 'doing').length;
    return RefreshIndicator(
      onRefresh: () =>
          remote ? desk.refresh(force: true) : Future<void>.value(),
      child: CustomScrollView(
        key: ValueKey(remote),
        physics: const AlwaysScrollableScrollPhysics(),
        slivers: [
          SliverPadding(
            padding: const EdgeInsets.fromLTRB(18, 8, 18, 0),
            sliver: SliverList.list(
              children: [
                Container(
                  padding: const EdgeInsets.all(20),
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(24),
                    color: pine,
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Expanded(
                            child: Text(
                              remote ? '电脑工作区' : '我的任务',
                              style: const TextStyle(
                                color: Colors.white,
                                fontWeight: FontWeight.w700,
                                fontSize: 22,
                              ),
                            ),
                          ),
                          badge(
                            remote
                                ? desk.connected
                                      ? (desk.write ? '可协作' : '只读')
                                      : '正在重连'
                                : '仅本机',
                            bg: const Color(0xff276c60),
                            fg: Colors.white,
                          ),
                        ],
                      ),
                      const SizedBox(height: 18),
                      Row(
                        children: [
                          count('待办', source.length - done - ongoing),
                          count('进行中', ongoing),
                          count('已完成', done),
                        ],
                      ),
                      const SizedBox(height: 13),
                      LinearProgressIndicator(
                        value: source.isEmpty ? 0 : done / source.length,
                        backgroundColor: const Color(0xff317469),
                        color: const Color(0xffb0ebc8),
                        borderRadius: BorderRadius.circular(6),
                      ),
                      if (remote)
                        Padding(
                          padding: const EdgeInsets.only(top: 12),
                          child: Text(
                            desk.host!,
                            style: const TextStyle(color: mint, fontSize: 12),
                          ),
                        ),
                    ],
                  ),
                ),
                const SizedBox(height: 16),
                if (source.isNotEmpty) ...[
                  TextField(
                    controller: search,
                    decoration: InputDecoration(
                      prefixIcon: const Icon(Icons.search_rounded),
                      hintText: remote ? '搜索标题、来源或 #编号' : '搜索标题或描述',
                      isDense: true,
                      suffixIcon: query.isEmpty
                          ? null
                          : IconButton(
                              onPressed: () {
                                search.clear();
                                setState(() => query = '');
                              },
                              icon: const Icon(Icons.close_rounded),
                            ),
                    ),
                    onChanged: (s) => setState(() => query = s),
                  ),
                  const SizedBox(height: 10),
                  selectors(
                    {'': '全部', ...stages},
                    stage,
                    (s) => setState(() => stage = s),
                  ),
                ],
                const SizedBox(height: 12),
                if (visible.isEmpty)
                  panel(
                    Column(
                      children: [
                        Icon(
                          source.isEmpty
                              ? Icons.task_alt_rounded
                              : Icons.search_off_rounded,
                          color: pine,
                          size: 36,
                        ),
                        const SizedBox(height: 10),
                        Text(
                          source.isNotEmpty
                              ? '没有匹配的任务'
                              : remote
                              ? '电脑端暂无共享任务'
                              : '从第一件事开始',
                          style: strong,
                        ),
                        const SizedBox(height: 6),
                        Text(
                          source.isNotEmpty
                              ? '试试别的关键词或状态。'
                              : remote
                              ? '在电脑或已授权的智能体中新建任务后，这里会自动更新。'
                              : '这里的任务只保存在手机。连接电脑后，可以选择要共享的内容。',
                          textAlign: TextAlign.center,
                          style: sub,
                        ),
                      ],
                    ),
                  ),
              ],
            ),
          ),
          SliverPadding(
            padding: const EdgeInsets.fromLTRB(18, 0, 18, 100),
            sliver: SliverList.builder(
              itemCount: visible.length,
              itemBuilder: (ctx, i) {
                final t = visible[i];
                return taskTile(
                  t,
                  () => Navigator.push(
                    context,
                    MaterialPageRoute(builder: (_) => Detail(desk, t, remote)),
                  ),
                );
              },
            ),
          ),
        ],
      ),
    );
  }

  Widget count(String label, int value) => Expanded(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '$value',
          style: const TextStyle(
            fontSize: 28,
            fontWeight: FontWeight.w600,
            height: 1,
            color: Colors.white,
          ),
        ),
        const SizedBox(height: 6),
        Text(label, style: const TextStyle(fontSize: 13, color: mint)),
      ],
    ),
  );

  Widget pairHint() => ListView(
    padding: const EdgeInsets.all(22),
    children: [
      const SizedBox(height: 40),
      const Icon(Icons.devices_rounded, size: 64, color: pine),
      const SizedBox(height: 20),
      const Text('接上电脑里的任务', style: headline, textAlign: TextAlign.center),
      const SizedBox(height: 12),
      const Text(
        '查看智能体的执行关系、进度和分组留言。电脑端允许协作写入时，你也可以创建和更新任务。',
        style: sub,
        textAlign: TextAlign.center,
      ),
      const SizedBox(height: 24),
      FilledButton.icon(
        onPressed: () => switchTab(2),
        icon: const Icon(Icons.qr_code_scanner),
        label: const Text('去连接电脑'),
      ),
    ],
  );

  Widget connection() => ListView(
    padding: const EdgeInsets.fromLTRB(20, 16, 20, 42),
    children: [
      const Text('连接电脑', style: headline),
      const SizedBox(height: 15),
      if (desk.paired)
        panel(
          Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  const Icon(Icons.desktop_windows_rounded, color: pine),
                  const SizedBox(width: 12),
                  Expanded(child: Text(desk.host!, style: strong)),
                ],
              ),
              const SizedBox(height: 12),
              Text(
                desk.connected
                    ? (desk.write ? '已连接 · 可协作' : '已连接 · 只读')
                    : '等待电脑重新上线',
                style: sub,
              ),
              const SizedBox(height: 18),
              FilledButton(
                onPressed: () => switchTab(1),
                child: const Text('查看共享任务'),
              ),
              TextButton(
                onPressed: desk.busy ? null : () => desk.disconnect(),
                child: const Text('断开并清除本次连接'),
              ),
              const Text('断开只会清除手机端会话。要撤销二维码，请在电脑上选择「停止并撤销链接」。', style: sub),
            ],
          ),
        )
      else
        panel(
          Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Text('在同一 Wi-Fi 下配对', style: strong),
              const SizedBox(height: 10),
              const Text(
                '1   在电脑上打开「连接与权限 → 手机接续」。\n\n2   选择「同一 Wi-Fi」和电脑地址，按需勾选写入权限，然后开启连接。\n\n3   用这里的扫码按钮扫描电脑屏幕。请勿转发配对码。',
                style: sub,
              ),
              const SizedBox(height: 20),
              FilledButton.icon(
                onPressed: desk.busy ? null : () => pair(true),
                icon: const Icon(Icons.qr_code_scanner_rounded),
                label: const Text('扫描配对码'),
              ),
              TextButton.icon(
                onPressed: desk.busy ? null : () => pair(false),
                icon: const Icon(Icons.content_paste_rounded),
                label: const Text('粘贴配对链接'),
              ),
            ],
          ),
        ),
      const SizedBox(height: 16),
      panel(
        const Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('离开家也能查看', style: strong),
            SizedBox(height: 8),
            Text(
              '若两台设备都已加入同一 Tailscale 私网，电脑端可选择「远程私网」并使用自己的 HTTPS 地址。不要将服务开放到公网。',
              style: sub,
            ),
            Divider(height: 26),
            Text(
              '会话最长 8 小时。退出应用进程后需要重新配对。手机不保存电脑的任务副本，也不能直接运行电脑命令。',
              style: sub,
            ),
          ],
        ),
      ),
    ],
  );
}
