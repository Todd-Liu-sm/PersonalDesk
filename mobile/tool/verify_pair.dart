// 仅改变测试连接的目的网卡，仍以证书中的真实目标 IP 验证 TLS。
import 'dart:convert';
import 'dart:io';

import 'package:personal_desk/network.dart';

class LocalTransport extends HttpOverrides {
  @override
  HttpClient createHttpClient(SecurityContext? context) {
    final client = super.createHttpClient(context);
    client.connectionFactory = (url, host, port) async {
      final socket = await Socket.connect('127.0.0.1', url.port);
      final secure = SecureSocket.secure(
        socket,
        host: url.host,
        context: context,
      );
      return ConnectionTask.fromSocket<Socket>(secure, socket.destroy);
    };
    return client;
  }
}

void check(bool ok) {
  if (!ok) throw StateError('测试失败');
}

Future<void> main() async {
  HttpOverrides.global = LocalTransport();
  final data = jsonDecode(await utf8.decoder.bind(stdin).join());
  final link = NetworkTasks(Pairing.parse(data['url']));
  final stale = NetworkTasks(Pairing.parse(data['wrongCertificate']));
  try {
    var rejected = false;
    try {
      await stale.call({'action': 'list'});
    } on DeskFailure catch (e) {
      rejected = e.message.contains('证书');
    }
    check(rejected);
    final initial = await link.call({'action': 'list'});
    check(initial['total'] == 1 && initial['write']);
    final existing = initial['items'].single;
    final id = existing['id'];
    final details = await link.call({'action': 'get', 'id': id});
    check(details['runs'].length == 2);
    final action = {
      'action': 'update',
      'id': id,
      'status': 'done',
      'revision': existing['revision'],
      'request': 'mobile-1',
    };
    await link.call(action);
    check((await link.call(action))['duplicate'] == true);
    try {
      await link.call({...action, 'request': 'mobile-2'});
      throw StateError('不应接受旧版本');
    } on DeskFailure catch (e) {
      check(e.message.contains('变更'));
    }
    await link.call({
      'action': 'post',
      'id': id,
      'channel': 'handoff',
      'body': '已复核',
      'request': 'mobile-3',
    });
    final group = await link.call({
      'action': 'get',
      'id': id,
      'channel': 'handoff',
    });
    check(group['recent'].single['body'] == '已复核');
    final next = await link.call({'action': 'cursor'});
    check(next['cursor'] > initial['cursor']);
    await link.call({
      'action': 'create',
      'title': '手机新任务',
      'description': '进入共享库',
      'priority': 'p1',
      'request': 'mobile-4',
    });
    stdout.writeln('TLS 证书、父子执行、手机写入、版本冲突、留言与增量游标通过');
  } finally {
    link.close();
    stale.close();
  }
}
