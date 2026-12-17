class ServerStatus {
  const ServerStatus({
    required this.id,
    required this.host,
    required this.isActive,
    required this.lastUpdate,
    required this.cpuUsedPercent,
    required this.memoryTotal,
    required this.memoryUsed,
    required this.memoryAvailable,
    required this.memoryUsedPercent,
    required this.diskSum,
    required this.diskCapacity,
    required this.diskCount,
    required this.criticalDisks,
  });

  final int id;
  final String host;
  final bool isActive;
  final DateTime? lastUpdate;
  final double cpuUsedPercent;
  final double memoryTotal;
  final double memoryUsed;
  final double memoryAvailable;
  final double memoryUsedPercent;
  final double diskSum;
  final double diskCapacity;
  final int diskCount;
  final int criticalDisks;

  factory ServerStatus.fromJson(Map<String, dynamic> json) {
    return ServerStatus(
      id: _asInt(json['id']),
      host: json['host']?.toString() ?? 'Unknown host',
      isActive: json['is_active'] == true,
      lastUpdate: _asDateTime(json['last_update']),
      cpuUsedPercent: _asDouble(json['cpu_used_percent']),
      memoryTotal: _asDouble(json['memory_total']),
      memoryUsed: _asDouble(json['memory_used']),
      memoryAvailable: _asDouble(json['memory_available']),
      memoryUsedPercent: _asDouble(json['memory_used_percent']),
      diskSum: _asDouble(json['disk_sum']),
      diskCapacity: _asDouble(json['disk_capacity']),
      diskCount: _asInt(json['disk_count']),
      criticalDisks: _asInt(json['critical_disks']),
    );
  }

  static double _asDouble(dynamic value) =>
      value is num ? value.toDouble() : 0;

  static int _asInt(dynamic value) => value is num ? value.toInt() : 0;

  static DateTime? _asDateTime(dynamic value) {
    if (value is! String || value.isEmpty) return null;
    return DateTime.tryParse(value);
  }
}
