import 'package:flutter/material.dart';

import '../models/server_status.dart';
import '../services/odoo_api.dart';

class DashboardScreen extends StatefulWidget {
  const DashboardScreen({
    required this.api,
    required this.onLogout,
    super.key,
  });

  final OdooApi api;
  final Future<void> Function() onLogout;

  @override
  State<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends State<DashboardScreen> {
  List<ServerStatus> _servers = const [];
  bool _isLoading = true;
  bool _sessionExpired = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _refresh();
  }

  Future<void> _refresh() async {
    setState(() {
      _isLoading = true;
      _error = null;
    });
    try {
      final servers = await widget.api.getServers();
      if (!mounted) return;
      setState(() {
        _servers = servers;
        _sessionExpired = false;
      });
    } on OdooApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _error = error.message;
        _sessionExpired = error is OdooSessionExpiredException;
      });
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  int get _activeCount => _servers.where((server) => server.isActive).length;

  Future<void> _logout() async {
    await widget.onLogout();
  }

  @override
  Widget build(BuildContext context) {
    final inactiveCount = _servers.length - _activeCount;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Máy chủ'),
        actions: [
          IconButton(
            tooltip: 'Làm mới',
            onPressed: _isLoading ? null : _refresh,
            icon: const Icon(Icons.refresh),
          ),
          IconButton(
            tooltip: 'Đăng xuất',
            onPressed: _logout,
            icon: const Icon(Icons.logout),
          ),
        ],
      ),
      body: _isLoading && _servers.isEmpty
          ? const Center(child: CircularProgressIndicator())
          : _error != null && _servers.isEmpty
              ? _MessageView(
                  icon: Icons.cloud_off_outlined,
                  message: _error!,
                  actionLabel: _sessionExpired ? 'Đăng nhập lại' : 'Thử lại',
                  onAction: _sessionExpired ? _logout : _refresh,
                )
              : RefreshIndicator(
                  onRefresh: _refresh,
                  child: ListView(
                    physics: const AlwaysScrollableScrollPhysics(),
                    padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
                    children: [
                      if (_error != null)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: MaterialBanner(
                            content: Text(_error!),
                            leading: const Icon(Icons.warning_amber_rounded),
                            actions: [
                              TextButton(
                                onPressed: _sessionExpired ? _logout : _refresh,
                                child: Text(
                                  _sessionExpired ? 'Đăng nhập lại' : 'Thử lại',
                                ),
                              ),
                            ],
                          ),
                        ),
                      _SummaryCard(
                        total: _servers.length,
                        active: _activeCount,
                        inactive: inactiveCount,
                      ),
                      const SizedBox(height: 16),
                      if (_servers.isEmpty)
                        const _MessageView(
                          icon: Icons.dns_outlined,
                          message: 'Chưa có máy chủ nào được ghi nhận.',
                        )
                      else
                        ..._servers.map(
                          (server) => Padding(
                            padding: const EdgeInsets.only(bottom: 12),
                            child: _ServerCard(server: server),
                          ),
                        ),
                    ],
                  ),
                ),
    );
  }
}

class _SummaryCard extends StatelessWidget {
  const _SummaryCard({
    required this.total,
    required this.active,
    required this.inactive,
  });

  final int total;
  final int active;
  final int inactive;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 18, horizontal: 12),
        child: Row(
          children: [
            _SummaryItem(label: 'Tổng host', value: total, color: Colors.blue),
            _SummaryItem(label: 'Hoạt động', value: active, color: Colors.green),
            _SummaryItem(label: 'Mất kết nối', value: inactive, color: Colors.red),
          ],
        ),
      ),
    );
  }
}

class _SummaryItem extends StatelessWidget {
  const _SummaryItem({
    required this.label,
    required this.value,
    required this.color,
  });

  final String label;
  final int value;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Expanded(
      child: Column(
        children: [
          Text(
            '$value',
            style: Theme.of(context)
                .textTheme
                .headlineSmall
                ?.copyWith(fontWeight: FontWeight.bold, color: color),
          ),
          const SizedBox(height: 4),
          Text(label, textAlign: TextAlign.center),
        ],
      ),
    );
  }
}

class _ServerCard extends StatelessWidget {
  const _ServerCard({required this.server});

  final ServerStatus server;

  @override
  Widget build(BuildContext context) {
    final statusColor = server.isActive ? Colors.green : Colors.red;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(Icons.circle, size: 12, color: statusColor),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    server.host,
                    style: Theme.of(context)
                        .textTheme
                        .titleMedium
                        ?.copyWith(fontWeight: FontWeight.w600),
                  ),
                ),
                Text(
                  server.isActive ? 'Hoạt động' : 'Mất kết nối',
                  style: TextStyle(
                    color: statusColor,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              'Cập nhật: ${_formatDateTime(server.lastUpdate)}',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            const SizedBox(height: 16),
            _MetricBar(
              label: 'CPU',
              percent: server.cpuUsedPercent,
              value: '${server.cpuUsedPercent.toStringAsFixed(1)}%',
            ),
            const SizedBox(height: 12),
            _MetricBar(
              label: 'RAM',
              percent: server.memoryUsedPercent,
              value:
                  '${server.memoryUsed.toStringAsFixed(1)} / ${server.memoryTotal.toStringAsFixed(1)} GB',
            ),
            const SizedBox(height: 12),
            _MetricBar(
              label: 'Ổ đĩa',
              percent: _diskPercent(server),
              value:
                  '${server.diskCapacity.toStringAsFixed(1)} / ${server.diskSum.toStringAsFixed(1)} GB',
            ),
            if (server.criticalDisks > 0) ...[
              const SizedBox(height: 12),
              Row(
                children: [
                  const Icon(Icons.warning_amber_rounded,
                      size: 18, color: Colors.deepOrange),
                  const SizedBox(width: 6),
                  Text(
                    '${server.criticalDisks} ổ đĩa vượt 80%',
                    style: const TextStyle(color: Colors.deepOrange),
                  ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }

  static double _diskPercent(ServerStatus server) {
    if (server.diskSum <= 0) return 0;
    return (server.diskCapacity / server.diskSum * 100)
        .clamp(0, 100)
        .toDouble();
  }

  static String _formatDateTime(DateTime? dateTime) {
    if (dateTime == null) return 'Chưa có dữ liệu';
    final local = dateTime.toLocal();
    final day = local.day.toString().padLeft(2, '0');
    final month = local.month.toString().padLeft(2, '0');
    final hour = local.hour.toString().padLeft(2, '0');
    final minute = local.minute.toString().padLeft(2, '0');
    return '$day/$month/${local.year} $hour:$minute';
  }
}

class _MetricBar extends StatelessWidget {
  const _MetricBar({
    required this.label,
    required this.percent,
    required this.value,
  });

  final String label;
  final double percent;
  final String value;

  @override
  Widget build(BuildContext context) {
    final normalized = (percent / 100).clamp(0.0, 1.0).toDouble();
    final color = percent >= 80
        ? Colors.deepOrange
        : Theme.of(context).colorScheme.primary;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(child: Text(label)),
            Text(value, style: Theme.of(context).textTheme.bodySmall),
          ],
        ),
        const SizedBox(height: 6),
        LinearProgressIndicator(
          value: normalized,
          minHeight: 6,
          borderRadius: BorderRadius.circular(4),
          color: color,
          backgroundColor: color.withAlpha(31),
        ),
      ],
    );
  }
}

class _MessageView extends StatelessWidget {
  const _MessageView({
    required this.icon,
    required this.message,
    this.actionLabel,
    this.onAction,
  });

  final IconData icon;
  final String message;
  final String? actionLabel;
  final VoidCallback? onAction;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 48, horizontal: 16),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 44, color: Colors.blueGrey),
          const SizedBox(height: 12),
          Text(message, textAlign: TextAlign.center),
          if (actionLabel != null && onAction != null) ...[
            const SizedBox(height: 16),
            OutlinedButton(
              onPressed: onAction,
              child: Text(actionLabel!),
            ),
          ],
        ],
      ),
    );
  }
}
