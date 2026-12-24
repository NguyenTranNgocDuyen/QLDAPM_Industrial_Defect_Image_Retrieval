import 'dart:convert';
import 'package:cosmetic_inspector/knowledge.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  testWidgets(
    'staff gets SQL price and partial result, new question clears stale price',
    (tester) async {
      final seen = <http.Request>[];
      await http.runWithClient(
        () async {
          await tester.pumpWidget(
            const MaterialApp(
              home: KnowledgeScreen(storePath: '/stores/test', owner: false),
            ),
          );
          await tester.pumpAndSettle();
          expect(find.byTooltip('Quản lý nguồn'), findsNothing);
          final q = find.byType(TextField);
          await tester.enterText(q, 'Thay pin iPhone 13 loại A?');
          final ask = find.widgetWithText(FilledButton, 'Tra cứu');
          await tester.ensureVisible(ask);
          await tester.tap(ask);
          await tester.pumpAndSettle();
          expect(find.text('Một phần tra cứu thành công'), findsOneWidget);
          expect(find.text('Tổng tham khảo: 550.000 đ'), findsOneWidget);
          expect(seen.where((r) => r.url.path.endsWith('/ask')).length, 1);
          final req = jsonDecode(seen.last.body) as Map;
          expect(req['mode'], 'both');
          expect(req['question'], 'Thay pin iPhone 13 loại A?');
          await tester.ensureVisible(q);
          await tester.enterText(q, 'Giá thay màn hình?');
          await tester.pumpAndSettle();
          expect(find.text('Tổng tham khảo: 550.000 đ'), findsNothing);
        },
        () => MockClient((request) async {
          seen.add(request);
          final result = request.url.path.endsWith('/catalog')
              ? {
                  'device': ['IPHONE_13'],
                  'service': ['THAY_PIN'],
                  'grade': ['LOAI_A'],
                }
              : {
                  'mode': 'both',
                  'status': 'partial',
                  'price': {
                    'status': 'answer',
                    'quote': {
                      'device': 'IPHONE_13',
                      'service': 'THAY_PIN',
                      'grade': 'LOAI_A',
                      'partVnd': 450000,
                      'laborVnd': 100000,
                      'totalVnd': 550000,
                      'effectiveFrom': '2026-12-21',
                    },
                  },
                  'document': {'status': 'unavailable'},
                };
          return http.Response(
            jsonEncode(result),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }),
      );
    },
  );
  testWidgets('staff expands suggestions and confirms a specific price', (
    tester,
  ) async {
    final devices = List.generate(6, (i) => 'IPHONE_${11 + i}');
    final requests = <Map>[];
    await http.runWithClient(
      () async {
        await tester.pumpWidget(
          const MaterialApp(
            home: KnowledgeScreen(storePath: '/stores/test', owner: false),
          ),
        );
        await tester.pumpAndSettle();
        await tester.enterText(find.byType(TextField), 'Thay pin loại A');
        Future<void> tapText(String label) async {
          final button = find.text(label);
          await tester.ensureVisible(button);
          await tester.pumpAndSettle();
          await tester.tap(button);
          await tester.pumpAndSettle();
        }

        await tapText('Tra cứu');
        expect(find.text('Cần chọn thêm mẫu máy.'), findsOneWidget);
        const last = 'iPhone 16 · Thay pin · Loại A';
        expect(find.text(last), findsNothing);
        await tapText('Xem thêm lựa chọn');
        expect(requests.length, 1);
        await tapText(last);
        expect(requests.last['selection']['device'], 'IPHONE_16');
        expect(find.text('Tổng tham khảo: 820.000 đ'), findsOneWidget);
      },
      () => MockClient((request) async {
        final catalog = request.url.path.endsWith('/catalog');
        if (!catalog) requests.add(jsonDecode(request.body) as Map);
        final response = catalog
            ? {
                'device': devices,
                'service': ['THAY_PIN'],
                'grade': ['LOAI_A'],
              }
            : requests.length == 1
            ? {
                'status': 'clarify',
                'price': {
                  'status': 'clarify',
                  'missing': ['device'],
                  'options': [
                    for (final d in devices)
                      {'device': d, 'service': 'THAY_PIN', 'grade': 'LOAI_A'},
                  ],
                },
              }
            : {
                'status': 'answer',
                'price': {
                  'status': 'answer',
                  'quote': {
                    ...requests.last['selection'] as Map,
                    'partVnd': 690000,
                    'laborVnd': 130000,
                    'totalVnd': 820000,
                    'effectiveFrom': '2026-12-21',
                  },
                },
              };
        return http.Response(jsonEncode(response), 200);
      }),
    );
  });
  testWidgets('owner can open Word and Excel admin workflow', (tester) async {
    var deleted = false;
    var priceDeleted = false;
    String? batchGroup;
    Map<String, dynamic>? priceGroup;
    http.Response jsonResponse(Object? data) => http.Response(
      jsonEncode(data),
      200,
      headers: {'content-type': 'application/json; charset=utf-8'},
    );
    await http.runWithClient(
      () async {
        await tester.pumpWidget(
          const MaterialApp(
            home: KnowledgeScreen(storePath: '/stores/test', owner: true),
          ),
        );
        await tester.pumpAndSettle();
        await tester.tap(find.byTooltip('Quản lý nguồn'));
        await tester.pumpAndSettle();
        expect(find.text('Tạo tài liệu'), findsOneWidget);
        expect(find.byTooltip('Tải phiên bản Word'), findsOneWidget);
        await tester.tap(find.text('Bảng giá'));
        await tester.pumpAndSettle();
        expect(find.text('Tạo mục bảng giá'), findsOneWidget);
        expect(find.text('Nhập Excel'), findsNothing);
        expect(find.byType(DatePickerDialog), findsNothing);
        expect(find.textContaining('1 / 2 dòng giá thay đổi'), findsOneWidget);
        await tester.tap(find.byTooltip('Làm mới'));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(find.textContaining('1 / 2 dòng giá thay đổi'), findsOneWidget);
        await tester.tap(find.textContaining('prices.xlsx'));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        expect(
          find.textContaining('Lan · 01:30 ngày 22/12/2026'),
          findsWidgets,
        );
        expect(find.text('lan@example.invalid'), findsOneWidget);
        await tester.tap(find.text('Đóng'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Tạo mục bảng giá'));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        await tester.enterText(
          find.widgetWithText(TextFormField, 'Tên mục'),
          'Giá thay pin',
        );
        await tester.pump();
        await tester.tap(find.widgetWithText(FilledButton, 'Tạo'));
        await tester.pumpAndSettle();
        expect(find.text('Giá thay pin'), findsOneWidget);
        expect(find.text('Nhập Excel'), findsOneWidget);
        expect(find.textContaining('prices.xlsx'), findsNothing);
        await tester.tap(find.text('Các mục bảng giá'));
        await tester.pumpAndSettle();
        expect(find.text('Nhập Excel'), findsNothing);
        await tester.tap(find.byTooltip('Thao tác mục bảng giá'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Đổi tên mục'));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        await tester.enterText(
          find.widgetWithText(TextFormField, 'Tên mục'),
          'Giá pin iPhone',
        );
        await tester.pump();
        await tester.tap(find.widgetWithText(FilledButton, 'Lưu'));
        await tester.pumpAndSettle();
        expect(find.text('Giá pin iPhone'), findsOneWidget);
        await tester.tap(find.byTooltip('Thao tác đợt nhập Excel'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Chuyển mục'));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        await tester.tap(find.text('Ngoài mục'));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        await tester.tap(find.text('Giá pin iPhone').last);
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        await tester.tap(find.widgetWithText(FilledButton, 'Chuyển'));
        await tester.pumpAndSettle();
        expect(batchGroup, 'group');
        expect(find.textContaining('prices.xlsx'), findsNothing);
        await tester.tap(find.text('Giá pin iPhone'));
        await tester.pumpAndSettle();
        expect(find.textContaining('prices.xlsx'), findsOneWidget);
        await tester.tap(find.text('Các mục bảng giá'));
        await tester.pumpAndSettle();
        await tester.tap(find.byTooltip('Thao tác mục bảng giá'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Xóa mục'));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        await tester.tap(find.widgetWithText(FilledButton, 'Xóa'));
        await tester.pumpAndSettle();
        expect(find.text('Giá pin iPhone'), findsNothing);
        await tester.tap(find.byTooltip('Thao tác đợt nhập Excel'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Xóa đợt nhập'));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        expect(
          find.textContaining('ngày trước vẫn tra cứu được'),
          findsOneWidget,
        );
        await tester.tap(find.widgetWithText(FilledButton, 'Xóa'));
        await tester.pumpAndSettle();
        expect(priceDeleted, isTrue);
        expect(find.textContaining('prices.xlsx'), findsNothing);
        await tester.tap(find.text('Tài liệu Word'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Tạo tài liệu'));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        expect(find.text('Tạo tài liệu mới'), findsOneWidget);
        await tester.tap(find.text('Hủy'));
        await tester.pumpAndSettle();
        await tester.tap(find.byTooltip('Thao tác tài liệu'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Xóa tài liệu'));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        await tester.tap(find.text('Hủy'));
        await tester.pumpAndSettle();
        expect(deleted, isFalse);
        await tester.tap(find.byTooltip('Thao tác tài liệu'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Xóa tài liệu'));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        await tester.tap(find.widgetWithText(FilledButton, 'Xóa tài liệu'));
        await tester.pumpAndSettle();
        expect(deleted, isTrue);
        expect(find.text('Nội quy'), findsNothing);
      },
      () => MockClient((request) async {
        final path = request.url.path;
        if (path.endsWith('/price-groups') ||
            path.endsWith('/price-groups/group')) {
          if (request.method == 'POST' || request.method == 'PATCH') {
            priceGroup = {
              'id': 'group',
              'title': jsonDecode(request.body)['title'],
            };
            return jsonResponse(priceGroup);
          }
          if (request.method == 'DELETE') {
            priceGroup = null;
            batchGroup = null;
            return http.Response('{"ok":true}', 200);
          }
          return jsonResponse([?priceGroup]);
        }
        if (path.endsWith('/price-imports/batch/group')) {
          expect(request.method, 'PATCH');
          batchGroup = jsonDecode(request.body)['groupId'] as String?;
          return jsonResponse({'ok': true});
        }
        if (path.endsWith('/price-imports/batch') &&
            request.method == 'DELETE') {
          expect(jsonDecode(request.body)['expectedStatus'], 'applied');
          priceDeleted = true;
          return jsonResponse({'ok': true});
        }
        if (request.method == 'DELETE') {
          expect(request.url.path, '/api/stores/test/knowledge/documents/test');
          deleted = true;
          return http.Response('{"ok":true}', 200);
        }
        final history = {
          'id': 'batch',
          'group_id': batchGroup,
          'source_filename': 'prices.xlsx',
          'effective_from': '2025-12-22',
          'status': 'applied',
          'applied_by_name': 'Lan',
          'applied_by_email': 'lan@example.invalid',
          'applied_at': '2026-12-21T18:30:00Z',
          'changed_count': 1,
          'row_count': 2,
        };
        final result = request.url.path.endsWith('/documents')
            ? [
                if (!deleted)
                  {'id': 'test', 'title': 'Nội quy', 'visibility': 'staff'},
              ]
            : request.url.path.endsWith('/catalog')
            ? {'device': <String>[], 'service': <String>[], 'grade': <String>[]}
            : request.url.path.endsWith('/batch')
            ? history
            : [
                if (!priceDeleted &&
                    request.url.queryParameters['group'] ==
                        (batchGroup ?? 'ungrouped'))
                  history,
              ];
        return http.Response(
          jsonEncode(result),
          200,
          headers: {'content-type': 'application/json; charset=utf-8'},
        );
      }),
    );
  });
}
