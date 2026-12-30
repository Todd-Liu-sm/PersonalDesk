import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:personal_desk/desk.dart';
import 'package:personal_desk/main.dart';
import 'package:personal_desk/hive.dart';

class Fixture implements TaskApi {
  bool revoked = false, closed = false, allowed = true, failOnce = false;
  bool offline = false;
  int revision = 3, reads = 0;
  final requests = <RowData>[];
  @override
  String get host => '192.168.0.8';
  @override
  void close() {
    closed = true;
  }

  @override
  Future<RowData> call(RowData request) async {
    requests.add(request);
    if (offline) throw const DeskFailure('电脑暂时离线', connectionLost: true);
    if (revoked) throw const DeskFailure('已撤销', revoked: true);
    final item = {
      'id': 'primary',
      'number': 8,
      'source': 'codex',
      'title': '整理跨端任务',
      'description': '核对测试场景',
      'status': 'doing',
      'revision': '$revision',
      'date': '2026-12-29',
    };
    switch (request['action']) {
      case 'cursor':
        return {'cursor': revision};
      case 'list':
        reads++;
        return {
          'cursor': revision,
          'total': 1,
          'items': [item],
          'write': allowed,
        };
      case 'get':
        return {
          'task': item,
          'groups': <RowData>[],
          'recent': <RowData>[],
          'runs': [
            {
              'seq': 1,
              'run': 'a',
              'actor': 'codex',
              'title': '总调度',
              'model': '演示模型 A',
              'state': 'running',
            },
            {
              'seq': 2,
              'run': 'b',
              'parent': 'a',
              'actor': 'dsh',
              'title': '资料整理',
              'model': '演示模型 B',
              'state': 'done',
              'tokens': 2000,
            },
            {
              'seq': 3,
              'run': 'c',
              'parent': 'a',
              'actor': 'opencode',
              'title': '独立复核',
              'model': '演示模型 C',
              'state': 'waiting',
            },
          ],
        };
      case 'post':
      case 'create':
      case 'update':
        if (failOnce) {
          failOnce = false;
          throw const DeskFailure('测试超时');
        }
        revision++;
        return {};
      default:
        throw StateError('未知操作');
    }
  }
}

void main() {
  test('严格限制配对协议、主机、端口、路径和凭证格式', () {
    final token = 'a' * 43;
    expect(
      Pairing.parse('http://127.0.0.1:17866/#$token').endpoint.toString(),
      'http://127.0.0.1:17866/api',
    );
    expect(
      Pairing.parse('https://desk.my-net.ts.net/#$token').endpoint.host,
      'desk.my-net.ts.net',
    );
    for (final origin in [
      'http://desk.my-net.ts.net',
      'https://public.example',
      'https://desk.my-net.ts.net.evil.example',
      'https://a:b@x.y.ts.net',
      'http://192.168.2.4:17866',
      'https://192.168.0.1:17866',
      'http://127.0.0.1:17866/path',
      'http://127.0.0.1:17865',
    ]) {
      expect(
        () => Pairing.parse('$origin/#$token'),
        throwsA(isA<DeskFailure>()),
      );
    }
    expect(
      () => Pairing.parse('https://8.8.8.8:17866/#$token.${"a" * 256}'),
      throwsA(isA<DeskFailure>()),
    );
  });
  test('首次建库、离线留言、重开与损坏保护', () async {
    final dir = await Directory.systemTemp.createTemp('desk-widget-');
    final file = File('${dir.path}/tasks.json');
    final d = Desk(PocketStore(file));
    await d.load();
    await d.add('本地草稿', '无网络', 'p1', remote: false);
    final t = d.local.single;
    await d.stage(t, 'doing', remote: false);
    await d.post(t['id'], 'decision', '先测试同步', remote: false);
    final second = Desk(PocketStore(file));
    await second.load();
    expect(second.local.single['status'], 'doing');
    expect(rows(second.local.single['notes']).single['body'], '先测试同步');
    await file.writeAsString('bad');
    final bad = Desk(PocketStore(file));
    await bad.load();
    expect(bad.damaged, isTrue);
    await expectLater(
      bad.add('禁止覆盖', '', 'p2', remote: false),
      throwsA(isA<DeskFailure>()),
    );
    expect(await file.readAsString(), 'bad');
    d.dispose();
    second.dispose();
    bad.dispose();
    await file.delete();
    await dir.delete();
  });
  test('本机隔离、轻量刷新、重试编号与撤权清除', () async {
    final desk = Desk(PocketStore(null));
    await desk.add('只在本机', '', 'p1', remote: false);
    final api = Fixture();
    await desk.connect(api);
    await desk.refresh();
    expect(api.reads, 1);
    expect(api.requests.toString().contains('只在本机'), false);
    api.revision++;
    await desk.refresh();
    expect(api.reads, 2);
    api.failOnce = true;
    await expectLater(
      desk.post('primary', 'decision', '同意', remote: true),
      throwsA(isA<DeskFailure>()),
    );
    await desk.post('primary', 'decision', '同意', remote: true);
    final writes = api.requests.where((x) => x['action'] == 'post');
    expect(writes.first['request'], writes.last['request']);
    api.revoked = true;
    await desk.refresh();
    expect(api.closed, true);
    expect(desk.shared, isEmpty);
    expect(desk.local, hasLength(1));
    final ro = Fixture()..allowed = false;
    await desk.connect(ro);
    await expectLater(
      desk.add('禁止写入', '', 'p2', remote: true),
      throwsA(isA<DeskFailure>()),
    );
    expect(ro.requests.length, 1);
    desk.dispose();
  });
  testWidgets('窄屏离线任务、分组留言与导航', (tester) async {
    tester.view.physicalSize = const Size(360, 760);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final desk = Desk(PocketStore(null));
    await tester.pumpWidget(PersonalDesk(desk));
    await tester.pumpAndSettle();
    await tester.tap(find.text('新建任务'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).first, '复盘开源计划');
    await tester.tap(find.text('保存到本机'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('复盘开源计划'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('进行中'));
    await tester.pumpAndSettle();
    expect(desk.local.single['status'], 'doing');
    await tester.tap(find.text('决定'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '保持开源');
    await tester.ensureVisible(find.text('保存留言'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('保存留言'));
    await tester.pumpAndSettle();
    expect(rows(desk.local.single['notes']).single['channel'], 'decision');
    await tester.pageBack();
    await tester.pumpAndSettle();
    await tester.tap(find.text('共享任务'));
    await tester.pumpAndSettle();
    expect(find.text('去连接电脑'), findsOneWidget);
    await tester.tap(find.text('去连接电脑'));
    await tester.pumpAndSettle();
    expect(find.text('扫描配对码'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    desk.dispose();
  });
  testWidgets('共享任务详情展示模型关系，撤权后不留正文', (tester) async {
    final desk = Desk(PocketStore(null));
    final api = Fixture();
    await desk.connect(api);
    await tester.pumpWidget(PersonalDesk(desk));
    await tester.pumpAndSettle();
    await tester.tap(find.text('共享任务'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('整理跨端任务'));
    await tester.pumpAndSettle();
    expect(find.byType(RunHive), findsOneWidget);
    expect(find.textContaining('演示模型 B'), findsOneWidget);
    expect(find.textContaining('由 3 调用'), findsNWidgets(2));
    api.revoked = true;
    await tester.pump(const Duration(seconds: 4));
    await tester.pumpAndSettle();
    expect(find.textContaining('整理跨端任务'), findsNothing);
    expect(find.textContaining('配对已结束'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    desk.dispose();
  });
  testWidgets('电脑直接停服时隐藏共享列表与详情，同一版本重连后重新读取', (tester) async {
    final desk = Desk(PocketStore(null));
    final api = Fixture();
    await desk.add('手机上的草稿', '', 'p1', remote: false);
    await desk.connect(api);
    await tester.pumpWidget(PersonalDesk(desk));
    await tester.pumpAndSettle();
    await tester.tap(find.text('共享任务'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('整理跨端任务'));
    await tester.pumpAndSettle();

    api.offline = true;
    await tester.pump(const Duration(seconds: 4));
    await tester.pumpAndSettle();
    expect(desk.paired, isTrue);
    expect(desk.connected, isFalse);
    expect(desk.shared, isEmpty);
    expect(desk.write, isFalse);
    expect(find.textContaining('共享内容已隐藏'), findsOneWidget);
    expect(find.textContaining('整理跨端任务'), findsNothing);
    expect(find.byType(RunHive), findsNothing);
    expect(desk.local.single['title'], '手机上的草稿');

    api.offline = false;
    await tester.pump(const Duration(seconds: 4));
    await tester.pumpAndSettle();
    expect(desk.connected, isTrue);
    expect(find.byType(RunHive), findsOneWidget);
    expect(find.text('整理跨端任务'), findsOneWidget);
    await tester.pageBack();
    await tester.pumpAndSettle();
    api.offline = true;
    await desk.refresh();
    await tester.pumpAndSettle();
    expect(find.textContaining('共享内容已隐藏'), findsOneWidget);
    expect(find.textContaining('整理跨端任务'), findsNothing);
    expect(find.text('新建共享任务'), findsNothing);
    await tester.pumpWidget(const SizedBox());
    desk.dispose();
  });
  testWidgets('蜂巢适配单宿主多执行及跨宿主节点', (tester) async {
    for (final users in [1, 2, 7]) {
      final data = List<RowData>.generate(
        12,
        (i) => {
          'actor': 'host-${i % users}',
          'run': '$i',
          'parent': i == 0 ? null : '${i - 1}',
          'state': 'running',
          'seq': i + 1,
        },
      );
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: SizedBox(width: 285, child: RunHive(data)),
            ),
          ),
        ),
      );
      await tester.pump();
      expect(tester.takeException(), isNull);
    }
  });
}
