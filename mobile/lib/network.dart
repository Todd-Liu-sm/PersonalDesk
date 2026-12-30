import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

typedef RowData = Map<String, dynamic>;

class DeskFailure implements Exception {
  final String message;
  final bool revoked;
  final bool connectionLost;
  const DeskFailure(
    this.message, {
    this.revoked = false,
    this.connectionLost = false,
  });
  @override
  String toString() => message;
}

/// 配对链接不落盘。局域网的临时证书只在这一个 HTTPS 客户端中受信。
class Pairing {
  final Uri endpoint;
  final String _key;
  final Uint8List? _certificate;
  Pairing._(this.endpoint, this._key, this._certificate);

  static Pairing parse(String raw) {
    const invalid = DeskFailure('请扫描电脑工作台显示的完整配对码');
    final s = raw.trim();
    if (s.length > 2500) throw invalid;
    final m = RegExp(
      r'^(https?://[a-z0-9.:-]+)/#([A-Za-z0-9_-]{43})(?:\.([A-Za-z0-9_-]{200,2000}))?$',
    ).firstMatch(s);
    if (m == null) throw invalid;
    final origin = m[1]!;
    final uri = Uri.tryParse(origin);
    if (uri == null || !uri.hasAuthority) throw invalid;
    if (origin == 'http://127.0.0.1:17866' ||
        RegExp(r'^https://[a-z0-9-]+\.(?:[a-z0-9-]+\.)+ts\.net$')
            .hasMatch(origin)) {
      if (m[3] != null) throw invalid;
      return Pairing._(uri.resolve('/api'), m[2]!, null);
    }
    final ip = InternetAddress.tryParse(uri.host);
    if (ip == null ||
        ip.type != InternetAddressType.IPv4 ||
        origin != 'https://${ip.address}:17866' ||
        m[3] == null) {
      throw invalid;
    }
    final b = ip.rawAddress;
    if (!(b[0] == 10 ||
        (b[0] == 172 && b[1] >= 16 && b[1] <= 31) ||
        (b[0] == 192 && b[1] == 168))) {
      throw invalid;
    }
    try {
      return Pairing._(
        uri.resolve('/api'),
        m[2]!,
        base64Url.decode(base64Url.normalize(m[3]!)),
      );
    } on FormatException {
      throw invalid;
    }
  }

  HttpClient client() {
    SecurityContext? context;
    if (_certificate != null) {
      context = SecurityContext(withTrustedRoots: false);
      final data = base64.encode(_certificate);
      final pem = [
        '-----BEGIN CERTIFICATE-----',
        for (int i = 0; i < data.length; i += 64)
          data.substring(i, min(i + 64, data.length)),
        '-----END CERTIFICATE-----',
        '',
      ].join('\n');
      context.setTrustedCertificatesBytes(utf8.encode(pem));
    }
    return HttpClient(context: context)
      ..connectionTimeout = const Duration(seconds: 6)
      ..autoUncompress = false
      ..findProxy = (_) => 'DIRECT';
  }
}

abstract interface class TaskApi {
  String get host;
  Future<RowData> call(RowData command);
  void close();
}

class NetworkTasks implements TaskApi {
  final Pairing pairing;
  final HttpClient _http;
  NetworkTasks(this.pairing) : _http = pairing.client();
  @override
  String get host => pairing.endpoint.host;
  @override
  void close() => _http.close(force: true);
  @override
  Future<RowData> call(RowData command) async {
    try {
      return await _post(command).timeout(const Duration(seconds: 12));
    } on DeskFailure {
      rethrow;
    } on HandshakeException {
      throw const DeskFailure('无法确认电脑证书，请检查时间并重新扫码', connectionLost: true);
    } catch (_) {
      throw const DeskFailure('暂时连不上电脑，请检查网络、配对时间和防火墙', connectionLost: true);
    }
  }

  Future<RowData> _post(RowData command) async {
    final req = await _http.postUrl(pairing.endpoint);
    req.followRedirects = false;
    req.headers
      ..set('Origin', pairing.endpoint.origin)
      ..set(HttpHeaders.authorizationHeader, 'Bearer ${pairing._key}')
      ..set(HttpHeaders.contentTypeHeader, 'application/json');
    req.add(utf8.encode(jsonEncode(command)));
    final response = await req.close();
    final data = BytesBuilder(copy: false);
    await for (final chunk in response) {
      if (data.length + chunk.length > 4194304) {
        throw const DeskFailure('任务信息过大，请在电脑上查看');
      }
      data.add(chunk);
    }
    if (response.statusCode == 403) {
      throw const DeskFailure('授权已撤销或过期，请重新配对', revoked: true);
    }
    final result = jsonDecode(utf8.decode(data.takeBytes())) as RowData;
    if (response.statusCode != 200) {
      throw DeskFailure((result['error'] as String?) ?? '操作未完成，请刷新');
    }
    return result;
  }
}
