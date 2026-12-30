import 'package:material_ui/material_ui.dart';

import 'desk.dart';

const pine = Color(0xff105c50),
    mint = Color(0xffd8f2e5),
    paper = Color(0xfff5f7f5),
    ink = Color(0xff182f2a),
    line = Color(0xffe1e9e4),
    gray = Color(0xff5e736c);
const strong = TextStyle(fontWeight: FontWeight.w600, fontSize: 16, color: ink);
const headline = TextStyle(
  fontWeight: FontWeight.bold,
  fontSize: 24,
  color: ink,
);
const sub = TextStyle(fontSize: 14, color: gray, height: 1.52);
const reconnecting = '共享内容已隐藏，正在重新连接电脑。';

String stamp(Object? value) {
  final t = DateTime.tryParse(value?.toString() ?? '')?.toLocal();
  if (t == null) return '';
  String pad(int n) => n.toString().padLeft(2, '0');
  return '${pad(t.month)}.${pad(t.day)}  ${pad(t.hour)}:${pad(t.minute)}';
}

Color accent(String s) => switch (s) {
  'done' => pine,
  'doing' || 'running' => const Color(0xff1d6491),
  'failed' => const Color(0xffb34235),
  'waiting' => const Color(0xff96590f),
  _ => gray,
};

Widget panel(Widget child) => Container(
  width: double.infinity,
  padding: const EdgeInsets.all(17),
  decoration: BoxDecoration(
    color: Colors.white,
    borderRadius: BorderRadius.circular(18),
    border: Border.all(color: line),
  ),
  child: child,
);

Widget badge(String text, {Color bg = mint, Color fg = pine}) => Container(
  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
  decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(20)),
  child: Text(
    text,
    style: TextStyle(color: fg, fontSize: 12, fontWeight: FontWeight.w600),
  ),
);

Widget selectors(
  Map<String, String> values,
  String active,
  ValueChanged<String> onTap,
) => SingleChildScrollView(
  scrollDirection: Axis.horizontal,
  child: Row(
    children: [
      for (final option in values.entries)
        Padding(
          padding: const EdgeInsets.only(right: 6),
          child: ChoiceChip(
            visualDensity: VisualDensity.compact,
            showCheckmark: false,
            label: Text(option.value),
            selected: option.key == active,
            backgroundColor: Colors.white,
            selectedColor: mint,
            side: BorderSide(color: option.key == active ? mint : line),
            labelStyle: TextStyle(
              color: option.key == active ? pine : gray,
              fontWeight: FontWeight.w600,
            ),
            onSelected: (_) => onTap(option.key),
          ),
        ),
    ],
  ),
);

Widget taskTile(RowData t, VoidCallback open) {
  final state = t['status'] as String;
  final fg = accent(state);
  final desc = t['description'] as String? ?? '';
  return Padding(
    padding: const EdgeInsets.only(bottom: 10),
    child: Material(
      color: Colors.white,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(18),
        side: const BorderSide(color: line),
      ),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: open,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Wrap(
                crossAxisAlignment: WrapCrossAlignment.center,
                spacing: 9,
                runSpacing: 4,
                children: [
                  badge(
                    stages[state] ?? state,
                    bg: fg.withValues(alpha: .1),
                    fg: fg,
                  ),
                  if (t['priority'] == 'p0' || t['priority'] == 'p1')
                    Text(
                      t['priority'] == 'p0' ? '紧急' : '优先',
                      style: const TextStyle(
                        color: Color(0xffb35332),
                        fontSize: 12,
                      ),
                    ),
                  Text(
                    [
                      if (t['number'] != null) '#${t["number"]}',
                      who(t['source']),
                      stamp(t['activityAt'] ?? t['revision']),
                    ].join(' · '),
                    style: const TextStyle(color: gray, fontSize: 12),
                  ),
                ],
              ),
              const SizedBox(height: 9),
              Text(
                t['title'],
                style: strong,
                maxLines: 3,
                overflow: TextOverflow.ellipsis,
              ),
              if (desc.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 5),
                  child: Text(
                    desc,
                    style: sub,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
            ],
          ),
        ),
      ),
    ),
  );
}

Future<bool> confirm(
  BuildContext context,
  String title,
  String body,
  String button,
) async =>
    (await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(title),
        content: SingleChildScrollView(child: Text(body)),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(button),
          ),
        ],
      ),
    )) ??
    false;
void notice(BuildContext context, String message) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(message)));
}

Future<bool> compose(
  BuildContext context,
  Desk desk, {
  required bool remote,
  RowData? from,
}) async {
  return (await showModalBottomSheet<bool>(
        context: context,
        isScrollControlled: true,
        useSafeArea: true,
        builder: (_) => Composer(desk: desk, remote: remote, from: from),
      )) ??
      false;
}

class Composer extends StatefulWidget {
  final Desk desk;
  final bool remote;
  final RowData? from;
  const Composer({
    required this.desk,
    required this.remote,
    required this.from,
    super.key,
  });
  @override
  State<Composer> createState() => _ComposerState();
}

class _ComposerState extends State<Composer> {
  late final title = TextEditingController(text: widget.from?['title']);
  late final description = TextEditingController(
    text: widget.from?['description'],
  );
  late String priority = widget.from?['priority'] ?? 'p2';
  String? error;
  bool saving = false;
  @override
  void dispose() {
    title.dispose();
    description.dispose();
    super.dispose();
  }

  Future<void> submit() async {
    if (saving) return;
    setState(() {
      saving = true;
      error = null;
    });
    try {
      await widget.desk.add(
        title.text,
        description.text,
        priority,
        remote: widget.remote,
      );
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) {
        setState(() {
          saving = false;
          error = e is DeskFailure ? e.message : '未能保存，请稍后重试';
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => SafeArea(
    child: SingleChildScrollView(
      padding: EdgeInsets.fromLTRB(
        20,
        20,
        20,
        20 + MediaQuery.viewInsetsOf(context).bottom,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(widget.remote ? '新建共享任务' : '新建本机任务', style: headline),
          const SizedBox(height: 8),
          Text(
            widget.remote ? '将写入电脑，已获授权的智能体可见。只提交下方内容。' : '只保存在这台手机上。',
            style: sub,
          ),
          const SizedBox(height: 15),
          TextField(
            controller: title,
            autofocus: true,
            decoration: const InputDecoration(labelText: '任务标题'),
            maxLength: 160,
          ),
          const SizedBox(height: 5),
          TextField(
            controller: description,
            maxLines: 3,
            decoration: const InputDecoration(labelText: '描述（选填）'),
            maxLength: 5000,
          ),
          selectors(
            {'p0': '紧急', 'p1': '优先', 'p2': '普通', 'p3': '稍后'},
            priority,
            (v) => setState(() => priority = v),
          ),
          const SizedBox(height: 12),
          if (error != null)
            Text(error!, style: const TextStyle(color: Colors.red)),
          FilledButton(
            onPressed: saving ? null : submit,
            child: Text(widget.remote ? '创建到电脑' : '保存到本机'),
          ),
        ],
      ),
    ),
  );
}
