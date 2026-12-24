import 'dart:js_interop';
import 'dart:typed_data';
import 'package:web/web.dart' as web;

void download(Uint8List bytes, String name) {
  final blob = web.Blob(
    [bytes.toJS].toJS,
    web.BlobPropertyBag(type: 'image/png'),
  );
  final url = web.URL.createObjectURL(blob);
  final link = web.HTMLAnchorElement()
    ..href = url
    ..download = '$name.png';
  link.click();
  Future.delayed(
    const Duration(seconds: 2),
    () => web.URL.revokeObjectURL(url),
  );
}
