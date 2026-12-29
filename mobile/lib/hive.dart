import 'package:material_ui/material_ui.dart';

import 'common.dart';
import 'desk.dart';
import 'vendor/dsh_go/hive_layout.dart';
import 'vendor/dsh_go/format_units.dart';

/// 将执行编号映射到蜂巢。只为明确登记的父子关系画线，未上报的模型与用量保持为空。
class RunHive extends StatelessWidget {
  final List<RowData> runs;
  const RunHive(this.runs, {super.key});
  @override
  Widget build(BuildContext context) {
    if (runs.isEmpty) {
      return const Text('还没有执行记录。智能体报告执行后，这里会显示调用关系和模型。', style: sub);
    }
    final ordinal = {for (final (i, r) in runs.indexed) r['run']: i + 1};
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('协作执行 · ${runs.length}', style: strong),
        if (runs.length > 1) ...[
          const SizedBox(height: 10),
          ClipRRect(
            borderRadius: BorderRadius.circular(16),
            child: ColoredBox(
              color: const Color(0xffeff6f2),
              child: SizedBox(
                height: runs.length <= 4 ? 160 : 220,
                child: CustomPaint(painter: Cells(runs.take(12).toList())),
              ),
            ),
          ),
          const SizedBox(height: 8),
          Text(
            runs.length > 12
                ? '图中显示最近 12 项，完整关系见下方。'
                : '节点编号对应下方执行记录，连线表示上级调用。',
            style: sub,
          ),
        ],
        for (final (i, r) in runs.indexed)
          Padding(
            padding: const EdgeInsets.only(top: 13),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                CircleAvatar(
                  radius: 15,
                  backgroundColor: accent(r['state']),
                  child: Text(
                    '${i + 1}',
                    style: const TextStyle(color: Colors.white, fontSize: 12),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(r['title'] ?? who(r['actor']), style: strong),
                      Text(
                        [
                          if (ordinal[r['parent']] != null)
                            '由 ${ordinal[r["parent"]]} 调用',
                          who(r['actor']),
                          runLabels[r['state']] ?? '未知',
                          stamp(r['at']),
                        ].join(' · '),
                        style: sub,
                      ),
                      Text(
                        [
                          if ((r['model'] ?? '').isNotEmpty)
                            r['model']
                          else
                            '未报告模型',
                          if (r['tokens'] != null)
                            '${formatTokens(r["tokens"])} tokens',
                        ].join(' · '),
                        style: sub,
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
      ],
    );
  }
}

class Cells extends CustomPainter {
  final List<RowData> nodes;
  Cells(this.nodes);
  @override
  void paint(Canvas canvas, Size size) {
    final groups = <String, List<String>>{};
    final indices = <String, int>{};
    for (final n in nodes) {
      final actor = n['actor'] as String;
      final list = groups.putIfAbsent(actor, () => []);
      if (list.length < 10) {
        list.add(n['run']);
      } else {
        groups['$actor-${n['run']}'] = [n['run']];
      }
    }
    final devices = groups.values.toList();
    for (final (i, g) in devices.indexed) {
      for (final id in g) {
        indices[id] = i;
      }
    }
    final joins = <(int, int)>{};
    for (final n in nodes) {
      final parent = indices[n['parent']], id = indices[n['run']];
      if (parent != null && id != null && parent != id) joins.add((parent, id));
    }
    final layout = HiveLayout.of(size, devices, joins.toList(), largest: 34);
    final radius = layout.radius;
    final outline = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1
      ..color = const Color(0x16639c87);
    for (final ghost in layout.ghosts) {
      canvas.drawPath(hiveHexagon(ghost.at, radius * .9), outline);
    }
    final link = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.3
      ..strokeCap = StrokeCap.round
      ..color = const Color(0xff55967c);
    for (final n in nodes) {
      final a = layout.cells[n['parent']], b = layout.cells[n['run']];
      if (a == null || b == null || a == b) continue;
      if (indices[n['parent']] == indices[n['run']]) {
        canvas.drawLine(a, b, link);
      } else {
        final points = layout.route(n['parent'], n['run']).points;
        canvas.drawPath(Path()..addPolygon([a, ...points, b], false), link);
      }
    }
    for (final (i, n) in nodes.indexed) {
      final at = layout.cells[n['run']]!;
      canvas.drawPath(
        hiveHexagon(at, radius * .79),
        Paint()..color = accent(n['state']),
      );
      final label = TextPainter(
        text: TextSpan(
          text: '${i + 1}',
          style: TextStyle(
            color: Colors.white,
            fontSize: (radius * .64).clamp(10, 17),
            fontWeight: FontWeight.bold,
          ),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      label.paint(canvas, at - Offset(label.width / 2, label.height / 2));
      label.dispose();
    }
  }

  @override
  bool shouldRepaint(Cells oldDelegate) =>
      oldDelegate.nodes.length != nodes.length ||
      nodes.indexed.any((e) => e.$2['seq'] != oldDelegate.nodes[e.$1]['seq']);
}
