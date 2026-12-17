import 'package:flutter/material.dart';

import 'screens/dashboard_screen.dart';
import 'screens/login_screen.dart';
import 'services/odoo_api.dart';

void main() {
  runApp(const ServerMonitorApp());
}

class ServerMonitorApp extends StatefulWidget {
  const ServerMonitorApp({super.key});

  @override
  State<ServerMonitorApp> createState() => _ServerMonitorAppState();
}

class _ServerMonitorAppState extends State<ServerMonitorApp> {
  final OdooApi _api = OdooApi();
  bool _isReady = false;
  bool _isAuthenticated = false;

  @override
  void initState() {
    super.initState();
    _restoreSession();
  }

  Future<void> _restoreSession() async {
    final restored = await _api.restoreSession();
    if (!mounted) return;
    setState(() {
      _isAuthenticated = restored;
      _isReady = true;
    });
  }

  void _onLogin() {
    setState(() => _isAuthenticated = true);
  }

  Future<void> _onLogout() async {
    await _api.logout();
    if (!mounted) return;
    setState(() => _isAuthenticated = false);
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Theo dõi máy chủ',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(
          seedColor: const Color(0xFF176B87),
          brightness: Brightness.light,
        ),
        useMaterial3: true,
        scaffoldBackgroundColor: const Color(0xFFF4F7FA),
      ),
      home: !_isReady
          ? const Scaffold(body: Center(child: CircularProgressIndicator()))
          : _isAuthenticated
              ? DashboardScreen(api: _api, onLogout: _onLogout)
              : LoginScreen(api: _api, onLogin: _onLogin),
    );
  }
}
