import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'core/theme/app_colors.dart';

const historyPageSize = 20;

class HistoryPageButtons extends StatelessWidget {
  final int page;
  final bool hasNext;
  final ValueChanged<int> onPage;
  const HistoryPageButtons({
    super.key,
    required this.page,
    required this.hasNext,
    required this.onPage,
  });

  @override
  Widget build(BuildContext context) {
    if (page == 0 && !hasNext) return const SizedBox.shrink();
    return Row(
      mainAxisAlignment: MainAxisAlignment.center,
      children: [
        IconButton(
          tooltip: 'Trang trước',
          onPressed: page > 0 ? () => onPage(page - 1) : null,
          icon: const Icon(Icons.chevron_left),
        ),
        Text('Trang ${page + 1}'),
        IconButton(
          tooltip: 'Trang sau',
          onPressed: hasNext ? () => onPage(page + 1) : null,
          icon: const Icon(Icons.chevron_right),
        ),
      ],
    );
  }
}

const ink = AppColors.ink,
    teal = AppColors.accent,
    muted = AppColors.secondary,
    mint = AppColors.accentSoft;
const blue = Color(0xff315acc), sky = Color(0xffe7efff);
const heading = TextStyle(
  fontWeight: FontWeight.w800,
  fontSize: 26,
  letterSpacing: -.7,
  color: ink,
);
const titleStyle = TextStyle(
  fontWeight: FontWeight.w700,
  fontSize: 17,
  color: ink,
);
const note = TextStyle(color: muted, height: 1.5, fontSize: 14);
const gap = SizedBox(height: 16), small = SizedBox(height: 8);

class Brand extends StatelessWidget {
  const Brand({super.key});
  @override
  Widget build(BuildContext context) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      Container(
        width: 39,
        height: 39,
        decoration: BoxDecoration(
          color: teal,
          borderRadius: BorderRadius.circular(12),
        ),
        child: const Stack(
          alignment: Alignment.center,
          children: [
            Icon(Icons.crop_free_rounded, color: Colors.white, size: 31),
            Icon(Icons.done_rounded, color: Colors.white, size: 17),
          ],
        ),
      ),
      const SizedBox(width: 10),
      const Text('Defect', style: heading),
    ],
  );
}

Widget badge(IconData icon, {Color color = teal, Color fill = mint}) =>
    Container(
      width: 44,
      height: 44,
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(14),
        color: fill,
      ),
      child: Icon(icon, color: color, size: 23),
    );
Widget panel(List<Widget> children, {double padding = 20}) => Card(
  child: Padding(
    padding: EdgeInsets.all(padding),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: children,
    ),
  ),
);
String stamp(String iso) {
  final d = DateTime.parse(iso).toLocal();
  String n(int value) => value.toString().padLeft(2, '0');
  return '${n(d.day)}/${n(d.month)}/${d.year} · ${n(d.hour)}:${n(d.minute)}';
}

class DeviceArt extends CustomPainter {
  const DeviceArt();
  @override
  void paint(Canvas c, Size size) {
    c.scale(size.width / 400, size.height / 280);
    void box(
      double x,
      double y,
      double w,
      double h,
      double radius,
      Color color, {
      Color? outline,
    }) {
      final r = RRect.fromRectAndRadius(
        Rect.fromLTWH(x, y, w, h),
        Radius.circular(radius),
      );
      c.drawRRect(r, Paint()..color = color);
      if (outline != null) {
        c.drawRRect(
          r,
          Paint()
            ..style = PaintingStyle.stroke
            ..strokeWidth = 2
            ..color = outline,
        );
      }
    }

    void dot(double x, double y, double r, Color color) =>
        c.drawCircle(Offset(x, y), r, Paint()..color = color);
    const dark = Color(0xff155467),
        edge = Color(0xff7ABAB5),
        white = Colors.white;
    dot(203, 134, 131, const Color(0xffCBF2E8));
    for (int i = 0; i < 19; i++) {
      for (int j = 0; j < 12; j++) {
        dot(18 + 20.0 * i, 22 + 20.0 * j, 1.2, const Color(0x35489B99));
      }
    }
    c.save();
    c.translate(106, 18);
    c.rotate(.20);
    box(7, 11, 117, 223, 21, const Color(0x25004455));
    box(0, 5, 117, 223, 21, dark);
    box(0, 0, 117, 223, 21, white, outline: dark);
    box(6, 7, 105, 209, 17, const Color(0xff8CDDD6));
    box(40, 12, 38, 8, 4, dark);
    for (double x in [23, 71]) {
      for (double y in [55, 103]) {
        final sign = x == 23 ? 1.0 : -1.0, sy = y == 55 ? 1.0 : -1.0;
        final line = Paint()
          ..color = white
          ..strokeWidth = 4
          ..strokeCap = StrokeCap.round;
        c.drawLine(Offset(x + sign * 13, y), Offset(x, y), line);
        c.drawLine(Offset(x, y), Offset(x, y + 13 * sy), line);
      }
    }
    box(12, 77, 88, 4, 2, teal);
    box(12, 150, 90, 55, 10, white);
    box(20, 162, 50, 5, 2, edge);
    box(20, 175, 72, 4, 2, mint);
    box(20, 185, 60, 4, 2, mint);
    c.restore();
    c.save();
    c.translate(137, 139);
    c.rotate(-.17);
    box(6, 16, 233, 113, 14, const Color(0x25004455));
    box(0, 8, 233, 113, 14, dark);
    box(0, 4, 233, 112, 14, edge);
    box(0, 0, 233, 112, 14, white, outline: dark);
    for (int row = 0; row < 4; row++) {
      for (int col = 0; col < 9; col++) {
        if (row == 3 && col > 1 && col < 6) continue;
        final x = 10.0 + 24 * col,
            y = 10.0 + 24 * row,
            w = row == 3 && col == 1 ? 116.0 : 20.0;
        box(x, y + 2, w, 19, 4, edge);
        box(
          x,
          y,
          w,
          18,
          4,
          row == 2 && col == 8
              ? teal
              : row == 0 && col == 0
              ? const Color(0xffFFC977)
              : const Color(0xffD5F3EF),
        );
        box(x + 5, y + 6, 5, 2, 1, dark.withValues(alpha: .4));
      }
    }
    c.restore();
    dot(297, 69, 32, white);
    dot(297, 69, 26, teal);
    final pen = Paint()
      ..color = white
      ..strokeWidth = 5
      ..strokeCap = StrokeCap.round;
    c.drawLine(const Offset(285, 69), const Offset(294, 78), pen);
    c.drawLine(const Offset(294, 78), const Offset(309, 60), pen);
  }

  @override
  bool shouldRepaint(DeviceArt oldDelegate) => false;
}

Widget illustration() => const AspectRatio(
  aspectRatio: 400 / 280,
  child: CustomPaint(painter: DeviceArt()),
);

class Input extends StatefulWidget {
  final TextEditingController controller;
  final String label;
  final IconData icon;
  final bool secret;
  final TextInputType? type;
  final Iterable<String>? autofillHints;
  final List<TextInputFormatter>? inputFormatters;
  final ValueChanged<String>? submit;
  const Input(
    this.controller,
    this.label,
    this.icon, {
    super.key,
    this.secret = false,
    this.type,
    this.autofillHints,
    this.inputFormatters,
    this.submit,
  });
  @override
  State<Input> createState() => _InputState();
}

class _InputState extends State<Input> {
  bool hidden = true;
  @override
  Widget build(BuildContext context) => TextField(
    controller: widget.controller,
    keyboardType: widget.type,
    obscureText: widget.secret && hidden,
    autocorrect: false,
    enableSuggestions: !widget.secret,
    autofillHints: widget.autofillHints,
    inputFormatters: widget.inputFormatters,
    onSubmitted: widget.submit,
    textInputAction: widget.submit == null
        ? TextInputAction.next
        : TextInputAction.done,
    decoration: InputDecoration(
      labelText: widget.label,
      prefixIcon: Icon(widget.icon, size: 21),
      suffixIcon: widget.secret
          ? IconButton(
              tooltip: hidden ? 'Hiện mật khẩu' : 'Ẩn mật khẩu',
              onPressed: () => setState(() => hidden = !hidden),
              icon: Icon(
                hidden
                    ? Icons.visibility_outlined
                    : Icons.visibility_off_outlined,
              ),
            )
          : null,
    ),
  );
}
