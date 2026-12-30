import 'package:material_ui/material_ui.dart';

import 'common.dart';
import 'desk.dart';
import 'hive.dart';

class Detail extends StatefulWidget {
  final Desk desk;
  final RowData initial;
  final bool remote;
  const Detail(this.desk, this.initial, this.remote, {super.key});
  @override
  State<Detail> createState() => _DetailState();
}

class _DetailState extends State<Detail> {
  late final String id = widget.initial['id'];
  Desk get desk => widget.desk;
  late RowData task = widget.initial;
  List<RowData> runs = [], messages = [], groups = [];
  String channel = 'progress';
  String? error;
  int seen = -1, request = 0;
  bool loading = false, ready = false, archived = false;
  final note = TextEditingController();
  final drafts = <String, String>{};
  RowData? reply;
  bool get writable =>
      !desk.busy &&
      ready &&
      !archived &&
      (widget.remote ? desk.write && desk.connected : !desk.damaged);

  @override
  void initState() {
    super.initState();
    desk.addListener(_changed);
    refresh();
  }

  void _changed() {
    if (!mounted) return;
    if (!widget.remote || !desk.paired || seen != desk.cursor) {
      refresh();
    } else {
      setState(() {});
    }
  }

  @override
  void dispose() {
    desk.removeListener(_changed);
    note.dispose();
    super.dispose();
  }

  Future<void> refresh({bool older = false}) async {
    final key = ++request;
    if (!widget.remote) {
      final t = desk.local.where((v) => v['id'] == id).firstOrNull;
      setState(() {
        archived = t == null;
        ready = t != null;
        if (t != null) {
          task = t;
          messages = rows(t['notes'])
              .where((e) => e['channel'] == channel)
              .toList();
        }
      });
      return;
    }
    seen = desk.cursor;
    if (!desk.paired || !desk.shared.any((v) => v['id'] == id)) {
      setState(() {
        archived = true;
        ready = loading = false;
        task = {'id': id};
        messages = [];
        runs = [];
        groups = [];
        reply = null;
        if (!desk.paired) {
          drafts.clear();
          note.clear();
        }
      });
      return;
    }
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final result = await desk.detail(
        id,
        channel,
        before: older && messages.isNotEmpty ? messages.first['seq'] : null,
      );
      if (!mounted || request != key) return;
      final incoming = rows(result['recent']);
      setState(() {
        task = result['task'];
        runs = rows(result['runs']).reversed.toList();
        groups = rows(result['groups']);
        final map = {
          for (final m in [...messages, ...incoming]) m['seq'] as int: m,
        };
        messages = map.values.toList()
          ..sort((a, b) => (a['seq'] as int).compareTo(b['seq']));
        ready = true;
        archived = false;
      });
    } on DeskFailure catch (e) {
      if (mounted && key == request) setState(() => error = e.message);
    } catch (_) {
      if (mounted && key == request) setState(() => error = '无法读取任务详情');
    } finally {
      if (mounted && key == request) setState(() => loading = false);
    }
  }

  void select(String next) {
    if (next == channel) return;
    drafts[channel] = note.text;
    note.text = drafts[next] ?? '';
    setState(() {
      channel = next;
      reply = null;
      messages = [];
    });
    refresh();
  }

  Future<void> stage(String next) async {
    if (!writable || next == task['status']) return;
    try {
      await desk.stage(task, next, remote: widget.remote);
      if (mounted) await refresh();
    } catch (e) {
      if (!mounted) return;
      notice(context, e is DeskFailure ? e.message : '未能更新任务');
      if (widget.remote) await desk.refresh(force: true);
      if (mounted) await refresh();
    }
  }

  Future<void> send() async {
    if (!writable || note.text.trim().isEmpty) return;
    final target = channel;
    final text = note.text;
    try {
      await desk.post(
        id,
        target,
        text,
        remote: widget.remote,
        reply: reply?['message'],
      );
      if (!mounted) return;
      if (channel == target && note.text == text) {
        note.clear();
        reply = null;
      }
      if (drafts[target] == text) drafts.remove(target);
      if (mounted) await refresh();
    } catch (e) {
      if (mounted) notice(context, e is DeskFailure ? e.message : '留言未发送，请重试');
    }
  }

  Future<void> remove() async {
    final yes = await confirm(
      context,
      '删除本机任务？',
      '会同时删除这条任务的本机留言，无法撤销。已在电脑创建的共享任务不受影响。',
      '删除',
    );
    if (!yes || !mounted) return;
    try {
      await desk.remove(id);
      if (mounted) Navigator.pop(context);
    } catch (_) {
      if (mounted) notice(context, '未能删除本机任务');
    }
  }

  @override
  Widget build(BuildContext context) {
    final counts = <String, int>{
      for (final item in groups) item['channel']: item['total'],
    };
    final canPost = widget.remote ? desk.write : !desk.damaged;
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.remote ? '共享任务' : '本机任务', style: strong),
        actions: [
          if (!widget.remote && !archived)
            IconButton(
              icon: const Icon(Icons.delete_outline),
              tooltip: '删除本机任务',
              onPressed: desk.busy ? null : remove,
            ),
          if (widget.remote && desk.paired)
            IconButton(
              icon: const Icon(Icons.refresh_rounded),
              tooltip: '刷新详情',
              onPressed: () =>
                  desk.connected ? refresh() : desk.refresh(force: true),
            ),
        ],
      ),
      body: SafeArea(
        top: false,
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 720),
            child: archived
                ? Text(
                    widget.remote && !desk.paired
                        ? '配对已结束，已清除共享内容。'
                        : widget.remote && !desk.connected
                        ? reconnecting
                        : '这条任务已归档或删除。',
                  )
                : ListView(
                    padding: const EdgeInsets.fromLTRB(18, 8, 18, 50),
                    children: [
                      if (loading) const LinearProgressIndicator(minHeight: 2),
                      if (error != null || widget.remote && desk.error != null)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: Text(
                            error ?? desk.error!,
                            style: const TextStyle(color: Colors.deepOrange),
                          ),
                        ),
                      panel(
                        Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Wrap(
                              spacing: 8,
                              runSpacing: 5,
                              crossAxisAlignment: WrapCrossAlignment.center,
                              children: [
                                badge(stages[task['status']] ?? '任务'),
                                Text(
                                  [
                                    if (task['number'] != null)
                                      '#${task["number"]}',
                                    who(task['source']),
                                    task['date'] ?? stamp(task['revision']),
                                  ].join(' · '),
                                  style: sub,
                                ),
                              ],
                            ),
                            const SizedBox(height: 13),
                            SelectableText(task['title'], style: headline),
                            if ((task['description'] ?? '').isNotEmpty)
                              Padding(
                                padding: const EdgeInsets.only(top: 12),
                                child: SelectableText(
                                  task['description'],
                                  style: sub,
                                ),
                              ),
                            if (canPost) ...[
                              const SizedBox(height: 12),
                              AbsorbPointer(
                                absorbing: !writable,
                                child: selectors(stages, task['status'], stage),
                              ),
                            ],
                            if (!widget.remote && desk.connected && desk.write)
                              TextButton.icon(
                                icon: const Icon(Icons.add_to_queue_rounded),
                                onPressed: !writable
                                    ? null
                                    : () async {
                                        final ok = await compose(
                                          context,
                                          desk,
                                          remote: true,
                                          from: task,
                                        );
                                        if (ok && context.mounted) {
                                          notice(
                                            context,
                                            '已创建共享任务。本机原件和留言保留在手机。',
                                          );
                                        }
                                      },
                                label: const Text('用标题和描述新建共享任务'),
                              ),
                          ],
                        ),
                      ),
                      if (widget.remote) ...[
                        const SizedBox(height: 14),
                        panel(RunHive(runs)),
                      ],
                      const SizedBox(height: 14),
                      panel(
                        Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            const Text('分组留言', style: strong),
                            const SizedBox(height: 8),
                            selectors(
                              {
                                for (final e in channels.entries)
                                  e.key: (counts[e.key] ?? 0) > 0
                                      ? '${e.value} ${counts[e.key]}'
                                      : e.value,
                              },
                              channel,
                              select,
                            ),
                            if ((counts[channel] ?? 0) > messages.length &&
                                messages.isNotEmpty)
                              TextButton(
                                onPressed: loading
                                    ? null
                                    : () => refresh(older: true),
                                child: const Text('加载更早的留言'),
                              ),
                            if (!loading && messages.isEmpty)
                              Padding(
                                padding: const EdgeInsets.symmetric(
                                  vertical: 17,
                                ),
                                child: Text(
                                  '「${channels[channel]}」还没有留言',
                                  style: sub,
                                ),
                              ),
                            for (final m in messages) message(m),
                            if (canPost) ...[
                              const SizedBox(height: 10),
                              if (reply != null)
                                Row(
                                  children: [
                                    Expanded(
                                      child: Text(
                                        '回复 · ${reply!["body"]}',
                                        overflow: TextOverflow.ellipsis,
                                      ),
                                    ),
                                    IconButton(
                                      onPressed: () =>
                                          setState(() => reply = null),
                                      icon: const Icon(Icons.close),
                                    ),
                                  ],
                                ),
                              TextField(
                                controller: note,
                                enabled: writable,
                                decoration: InputDecoration(
                                  hintText: '写一条${channels[channel]}…',
                                ),
                                minLines: 1,
                                maxLines: 5,
                                maxLength: 2400,
                              ),
                              Align(
                                alignment: Alignment.centerRight,
                                child: FilledButton.icon(
                                  onPressed: writable ? send : null,
                                  label: Text(widget.remote ? '发送留言' : '保存留言'),
                                  icon: const Icon(
                                    Icons.send_rounded,
                                    size: 17,
                                  ),
                                ),
                              ),
                            ] else
                              const Text('本次连接为只读', style: sub),
                          ],
                        ),
                      ),
                    ],
                  ),
          ),
        ),
      ),
    );
  }

  Widget message(RowData m) {
    final quoted = m['reply'] == null
        ? null
        : messages.where((e) => e['message'] == m['reply']).firstOrNull;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Divider(height: 20),
        Row(
          children: [
            Expanded(
              child: Text('${who(m["actor"])} · ${stamp(m["at"])}', style: sub),
            ),
            if (writable)
              IconButton(
                icon: const Icon(Icons.reply_rounded, size: 20),
                tooltip: '回复',
                onPressed: () => setState(() => reply = m),
              ),
          ],
        ),
        if (m['reply'] != null)
          Text(
            '↳ ${quoted?["body"] ?? "较早的留言"}',
            style: sub,
            overflow: TextOverflow.ellipsis,
            maxLines: 2,
          ),
        SelectableText(m['body'] ?? ''),
      ],
    );
  }
}
