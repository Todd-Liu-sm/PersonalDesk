import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter/foundation.dart';

import 'network.dart';
export 'network.dart';

const stages = {'todo': '待办', 'doing': '进行中', 'done': '已完成'};
const channels = {
  'progress': '进展',
  'request': '求助',
  'decision': '决定',
  'handoff': '交接',
};
const agents = {
  'codex': 'Codex',
  'opencode': 'OpenCode',
  'dsh': 'DSH',
  'dsh-local': 'DSH',
  'claude-code': 'Claude Code',
  'claude-desktop': 'Claude',
  'trae': 'TRAE',
  'manual': '工作台',
  'user': '工作台',
  'mobile': '手机',
  'local': '本机',
};
const runLabels = {
  'running': '执行中',
  'waiting': '待确认',
  'failed': '失败',
  'done': '完成',
  'cancelled': '停止',
};
String who(Object? value) => agents[value] ?? value?.toString() ?? '未知';
List<RowData> rows(Object? value) =>
    (value as List? ?? const []).cast<RowData>();
String requestId() {
  final random = Random.secure();
  return base64Url.encode(List.generate(18, (_) => random.nextInt(256)));
}

class PocketStore {
  final File? file;
  PocketStore(this.file);
  Future<List<RowData>> read() async {
    final dest = file;
    if (dest == null || !await dest.exists()) return [];
    final data = jsonDecode(await dest.readAsString());
    if (data['version'] != 1 || data['tasks'] is! List) {
      throw const FormatException('无效的本机任务库');
    }
    final values = rows(data['tasks']).toList();
    for (final v in values) {
      if (v['id'] is! String ||
          v['title'] is! String ||
          !stages.containsKey(v['status']) ||
          v['notes'] is! List) {
        throw const FormatException();
      }
    }
    return values;
  }

  Future<void> save(List<RowData> tasks) async {
    final dest = file;
    if (dest == null) return;
    await dest.parent.create(recursive: true);
    final temp = File('${dest.path}.new');
    await temp.writeAsString(
      jsonEncode({'version': 1, 'tasks': tasks}),
      flush: true,
    );
    await temp.rename(dest.path);
  }
}

class Desk extends ChangeNotifier {
  final PocketStore pocket;
  Desk(this.pocket);
  TaskApi? _api;
  List<RowData> local = [], shared = [];
  bool write = false,
      busy = false,
      connected = false,
      damaged = false,
      _refreshing = false,
      _disposed = false;
  String? error;
  int _cursor = -1;
  int get cursor => _cursor;
  String? get host => _api?.host;
  bool get paired => _api != null;
  final Map<String, String> _pending = {};
  void _emit() {
    if (!_disposed) notifyListeners();
  }

  Future<void> load() async {
    try {
      local = await pocket.read();
    } catch (_) {
      damaged = true;
      error = '无法读取本机任务。已暂停写入，避免覆盖原文件。';
    }
    _emit();
  }

  Future<void> connect(TaskApi api) async {
    if (busy) {
      api.close();
      throw const DeskFailure('请等上次操作完成');
    }
    busy = true;
    _emit();
    try {
      final result = await _read(api);
      if (_disposed) {
        api.close();
        return;
      }
      disconnect(quiet: true);
      _api = api;
      _apply(result);
    } catch (_) {
      api.close();
      rethrow;
    } finally {
      busy = false;
      _emit();
    }
  }

  Future<RowData> _read(TaskApi api) async {
    // 翻页期间若发生修改，保留第一页的游标，下次轮询重读。
    final first = await api.call({'action': 'list', 'offset': 0});
    final values = rows(first['items']).toList();
    final total = first['total'] as int;
    while (values.length < total) {
      final next = await api.call({'action': 'list', 'offset': values.length});
      final page = rows(next['items']);
      if (page.isEmpty) break;
      values.addAll(page);
    }
    final map = {for (final t in values) t['id'] as String: t};
    return {...first, 'items': map.values.toList()};
  }

  void _apply(RowData result) {
    shared = rows(result['items']);
    _cursor = result['cursor'] as int;
    write = result['write'] == true;
    connected = true;
    error = null;
  }

  void _failure(Object e) {
    if (e is DeskFailure && e.revoked) disconnect(quiet: true);
    // 电脑直接关闭服务时收不到 403。先隐藏旧数据，保留连接以便短暂断网后自动重试。
    connected = write = false;
    shared = [];
    _cursor = -1;
    error = e is DeskFailure ? e.message : '电脑连接中断，稍后将自动重试';
  }

  Future<void> refresh({bool force = false}) async {
    final api = _api;
    if (api == null || _refreshing || busy) return;
    _refreshing = true;
    try {
      if (!force && connected) {
        final head = await api.call({'action': 'cursor'});
        if (api != _api || head['cursor'] == _cursor) return;
      }
      final result = await _read(api);
      if (api == _api && !busy && (result['cursor'] as int) >= _cursor) {
        _apply(result);
      }
    } catch (e) {
      if (api == _api) _failure(e);
    } finally {
      _refreshing = false;
    }
    if (api == _api || error != null) _emit();
  }

  void disconnect({bool quiet = false}) {
    _api?.close();
    _api = null;
    connected = write = false;
    shared = [];
    _cursor = -1;
    _pending.clear();
    error = null;
    if (!quiet) _emit();
  }

  Future<RowData> detail(String id, String? channel, {int? before}) async {
    final api = _api;
    if (api == null) throw const DeskFailure('连接已关闭');
    try {
      final data = await api.call({
        'action': 'get',
        'id': id,
        'channel': ?channel,
        'before': ?before,
      });
      if (api != _api) throw const DeskFailure('配对已变更');
      return data;
    } on DeskFailure catch (e) {
      if (api == _api && (e.revoked || e.connectionLost)) {
        _failure(e);
        _emit();
      }
      rethrow;
    }
  }

  Future<void> _remote(RowData action) async {
    final api = _api;
    if (api == null || !write || !connected) {
      throw const DeskFailure('当前连接不可写入');
    }
    // 超时后重试同一操作沿用原请求编号，避免二次写入。
    final key = jsonEncode(action);
    final request = _pending.putIfAbsent(key, requestId);
    try {
      await api.call({...action, 'request': request});
      if (api != _api) throw const DeskFailure('配对已变更');
      _pending.remove(key);
      try {
        final result = await _read(api);
        if (api == _api) _apply(result);
      } catch (e) {
        if (api == _api) _failure(e);
      }
    } on DeskFailure catch (e) {
      if (api == _api && (e.revoked || e.connectionLost)) _failure(e);
      rethrow;
    }
  }

  Future<void> _save(List<RowData> items) async {
    if (damaged) throw const DeskFailure('本机任务库不可写入');
    try {
      await pocket.save(items);
      local = items;
    } on FileSystemException {
      throw const DeskFailure('无法写入手机，请检查剩余空间');
    }
  }

  Future<void> _mutate(Future<void> Function() fn) async {
    if (busy) throw const DeskFailure('请等上次操作完成');
    busy = true;
    _emit();
    try {
      await fn();
    } finally {
      busy = false;
      _emit();
    }
  }

  Future<void> add(
    String title,
    String description,
    String priority, {
    required bool remote,
  }) => _mutate(() async {
    if (title.trim().isEmpty) throw const DeskFailure('请填写任务标题');
    if (remote) {
      await _remote({
        'action': 'create',
        'title': title.trim(),
        'description': description.trim(),
        'priority': priority,
      });
      return;
    }
    final now = DateTime.now().toUtc().toIso8601String();
    await _save([
      {
        'id': requestId(),
        'source': 'local',
        'status': 'todo',
        'title': title.trim(),
        'description': description.trim(),
        'priority': priority,
        'created': now,
        'revision': now,
        'notes': <RowData>[],
      },
      ...local,
    ]);
  });
  Future<void> stage(RowData item, String value, {required bool remote}) =>
      _mutate(() async {
        if (!stages.containsKey(value)) throw const DeskFailure('状态无效');
        if (remote) {
          await _remote({
            'action': 'update',
            'id': item['id'],
            'revision': item['revision'],
            'status': value,
          });
        } else {
          await _save([
            for (final t in local)
              if (t['id'] == item['id'])
                {
                  ...t,
                  'status': value,
                  'revision': DateTime.now().toUtc().toIso8601String(),
                }
              else
                t,
          ]);
        }
      });
  Future<void> post(
    String id,
    String channel,
    String text, {
    required bool remote,
    String? reply,
  }) => _mutate(() async {
    if (text.trim().isEmpty) throw const DeskFailure('请填写留言');
    if (remote) {
      await _remote({
        'action': 'post',
        'id': id,
        'channel': channel,
        'body': text.trim(),
        'reply': ?reply,
      });
    } else {
      await _save([
        for (final t in local)
          if (t['id'] == id)
            {
              ...t,
              'notes': [
                ...rows(t['notes']),
                {
                  'channel': channel,
                  'actor': 'local',
                  'body': text.trim(),
                  'at': DateTime.now().toUtc().toIso8601String(),
                  'message': requestId(),
                  'reply': reply,
                },
              ],
            }
          else
            t,
      ]);
    }
  });
  Future<void> remove(String id) =>
      _mutate(() => _save(local.where((t) => t['id'] != id).toList()));
  @override
  void dispose() {
    _disposed = true;
    disconnect(quiet: true);
    super.dispose();
  }
}
