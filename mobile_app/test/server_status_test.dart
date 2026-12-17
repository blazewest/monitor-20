import 'package:flutter_test/flutter_test.dart';
import 'package:server_monitor_app/models/server_status.dart';

void main() {
  test('parses the Odoo dashboard response fields', () {
    final server = ServerStatus.fromJson({
      'id': 12,
      'host': 'app-01',
      'is_active': true,
      'last_update': '2026-12-17 10:00:00',
      'cpu_used_percent': 17.5,
      'memory_total': 16,
      'memory_used': 8.25,
      'memory_available': 7.75,
      'memory_used_percent': 51.6,
      'disk_sum': 500,
      'disk_capacity': 275,
      'disk_count': 2,
      'critical_disks': 1,
    });

    expect(server.id, 12);
    expect(server.host, 'app-01');
    expect(server.isActive, isTrue);
    expect(server.cpuUsedPercent, 17.5);
    expect(server.memoryUsed, 8.25);
    expect(server.diskSum, 500);
    expect(server.criticalDisks, 1);
    expect(server.lastUpdate, isNotNull);
  });

  test('uses safe defaults for missing optional metrics', () {
    final server = ServerStatus.fromJson({
      'id': 1,
      'host': 'unknown',
    });

    expect(server.isActive, isFalse);
    expect(server.cpuUsedPercent, 0);
    expect(server.memoryTotal, 0);
    expect(server.diskCount, 0);
    expect(server.lastUpdate, isNull);
  });
}
