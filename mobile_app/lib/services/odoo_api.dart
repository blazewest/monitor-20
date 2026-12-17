import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../models/server_status.dart';

class OdooApiException implements Exception {
  const OdooApiException(this.message);

  final String message;

  @override
  String toString() => message;
}

class OdooSessionExpiredException extends OdooApiException {
  const OdooSessionExpiredException()
      : super('Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.');
}

class OdooApi {
  OdooApi({FlutterSecureStorage? storage})
      : _storage = storage ?? const FlutterSecureStorage();

  static const _serverUrlKey = 'odoo_server_url';
  static const _databaseKey = 'odoo_database';
  static const _sessionIdKey = 'odoo_session_id';

  final FlutterSecureStorage _storage;
  final HttpClient _client = HttpClient()
    ..connectionTimeout = const Duration(seconds: 15);

  String? _serverUrl;
  String? _database;
  String? _sessionId;

  String? get savedServerUrl => _serverUrl;
  String? get savedDatabase => _database;

  Future<bool> restoreSession() async {
    _serverUrl = await _storage.read(key: _serverUrlKey);
    _database = await _storage.read(key: _databaseKey);
    _sessionId = await _storage.read(key: _sessionIdKey);
    return _serverUrl != null && _database != null && _sessionId != null;
  }

  Future<void> login({
    required String serverUrl,
    required String database,
    required String username,
    required String password,
  }) async {
    final baseUri = _parseServerUrl(serverUrl);
    final normalizedUrl = baseUri.toString().replaceAll(RegExp(r'/+$'), '');
    final uri = _endpoint(baseUri, '/web/session/authenticate');
    late HttpClientResponse response;
    late String body;
    try {
      final request = await _client.postUrl(uri);
      request.headers.contentType = ContentType.json;
      request.headers.set(HttpHeaders.acceptHeader, 'application/json');
      request.followRedirects = false;
      request.write(jsonEncode({
        'jsonrpc': '2.0',
        'method': 'call',
        'params': {
          'db': database.trim(),
          'login': username.trim(),
          'password': password,
        },
        'id': DateTime.now().millisecondsSinceEpoch,
      }));

      response = await request.close();
      body = await response.transform(utf8.decoder).join();
    } on IOException {
      throw const OdooApiException(
        'Không thể kết nối Odoo. Kiểm tra URL và mạng của bạn.',
      );
    } on TimeoutException {
      throw const OdooApiException('Kết nối Odoo quá thời gian chờ.');
    }

    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw const OdooApiException(
        'Không đăng nhập được. Kiểm tra URL máy chủ và kết nối mạng.',
      );
    }

    final payload = _decodeJsonObject(body);
    if (payload.containsKey('error')) {
      throw const OdooApiException(
        'Đăng nhập thất bại. Kiểm tra database và tài khoản Odoo.',
      );
    }

    final result = payload['result'];
    if (result is! Map<String, dynamic> || result['uid'] == null) {
      throw const OdooApiException(
        'Tài khoản này chưa thể đăng nhập bằng app (có thể đang bật MFA).',
      );
    }

    String? sessionId;
    for (final cookie in response.cookies) {
      if (cookie.name == 'session_id') {
        sessionId = cookie.value;
        break;
      }
    }
    if (sessionId == null || sessionId.isEmpty) {
      throw const OdooApiException(
        'Odoo không trả về phiên đăng nhập. Kiểm tra cấu hình máy chủ.',
      );
    }

    _serverUrl = normalizedUrl;
    _database = database.trim();
    _sessionId = sessionId;
    await _storage.write(key: _serverUrlKey, value: _serverUrl);
    await _storage.write(key: _databaseKey, value: _database);
    await _storage.write(key: _sessionIdKey, value: _sessionId);
  }

  Future<List<ServerStatus>> getServers() async {
    final baseUrl = _serverUrl;
    final sessionId = _sessionId;
    if (baseUrl == null || sessionId == null) {
      throw const OdooSessionExpiredException();
    }

    final request = await _client.getUrl(
      _endpoint(_parseServerUrl(baseUrl), '/api/mobile/servers'),
    );
    request.headers.set(HttpHeaders.acceptHeader, 'application/json');
    request.headers.set(HttpHeaders.cookieHeader, 'session_id=$sessionId');
    request.followRedirects = false;

    late HttpClientResponse response;
    late String body;
    try {
      response = await request.close();
      body = await response.transform(utf8.decoder).join();
    } on IOException {
      throw const OdooApiException(
        'Không thể kết nối Odoo. Kiểm tra URL và mạng của bạn.',
      );
    } on TimeoutException {
      throw const OdooApiException('Kết nối Odoo quá thời gian chờ.');
    }
    if (response.isRedirect ||
        response.statusCode == HttpStatus.unauthorized) {
      await _clearSession();
      throw const OdooSessionExpiredException();
    }
    if (response.statusCode == HttpStatus.forbidden) {
      throw const OdooApiException(
        'Tài khoản Odoo không có quyền xem dữ liệu máy chủ.',
      );
    }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw OdooApiException(
        'Không tải được dữ liệu máy chủ (HTTP ${response.statusCode}).',
      );
    }

    final payload = _decodeJsonObject(body);
    final rows = payload['data'];
    if (rows is! List) {
      throw const OdooApiException('Odoo trả về dữ liệu máy chủ không hợp lệ.');
    }

    return rows.map((row) {
      if (row is! Map<String, dynamic>) {
        throw const OdooApiException(
          'Odoo trả về dữ liệu máy chủ không hợp lệ.',
        );
      }
      return ServerStatus.fromJson(row);
    }).toList(growable: false);
  }

  Future<void> logout() async {
    await _clearSession();
  }

  Future<void> _clearSession() async {
    _sessionId = null;
    await _storage.delete(key: _sessionIdKey);
  }

  static Uri _parseServerUrl(String value) {
    final uri = Uri.tryParse(value.trim());
    if (uri == null ||
        !uri.hasAuthority ||
        uri.host.isEmpty ||
        uri.userInfo.isNotEmpty ||
        uri.hasQuery ||
        uri.hasFragment ||
        !const ['http', 'https'].contains(uri.scheme)) {
      throw const OdooApiException(
        'Nhập URL Odoo hợp lệ, ví dụ https://odoo.example.com.',
      );
    }
    final isLoopback =
        uri.host == 'localhost' || uri.host == '127.0.0.1' || uri.host == '::1';
    if (uri.scheme != 'https' && !isLoopback) {
      throw const OdooApiException(
        'Dùng HTTPS để bảo vệ mật khẩu và phiên đăng nhập.',
      );
    }
    return uri;
  }

  static Uri _endpoint(Uri baseUri, String path) {
    final basePath = baseUri.path.replaceFirst(RegExp(r'/$'), '');
    return baseUri.replace(
      path: '$basePath$path',
      query: null,
      fragment: null,
    );
  }

  static Map<String, dynamic> _decodeJsonObject(String body) {
    try {
      final decoded = jsonDecode(body);
      if (decoded is Map<String, dynamic>) return decoded;
    } on FormatException {
      // The caller reports a user-facing error for an unexpected server response.
    }
    throw const OdooApiException(
      'Odoo trả về phản hồi không hợp lệ. Kiểm tra URL và cấu hình máy chủ.',
    );
  }
}
