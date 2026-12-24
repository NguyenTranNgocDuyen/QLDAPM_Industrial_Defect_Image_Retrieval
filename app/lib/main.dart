import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'core/theme/app_theme.dart';
import 'core/services/session.dart';
import 'visuals.dart';
import 'auth.dart';
import 'workspace.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const ProviderScope(child: CosmeticInspectorApp()));
  Session.restore();
}

class CosmeticInspectorApp extends StatelessWidget {
  const CosmeticInspectorApp({super.key});
  @override
  Widget build(BuildContext context) => ValueListenableBuilder<Json?>(
    valueListenable: Session.state,
    builder: (context, data, _) => MaterialApp(
      key: ValueKey((
        data?['user']?['id'],
        data?['store']?['id'],
        data?['store']?['role'],
      )),
      title: 'Defect',
      debugShowCheckedModeBanner: false,
      theme: AppTheme.lightTheme,
      themeMode: ThemeMode.light,
      home: data == null
          ? ValueListenableBuilder(
              valueListenable: Session.error,
              builder: (context, error, _) => Scaffold(
                body: Center(
                  child: error == null
                      ? const CircularProgressIndicator()
                      : Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const Brand(),
                            gap,
                            Text(error),
                            gap,
                            FilledButton(
                              onPressed: Session.restore,
                              child: const Text('Thử lại'),
                            ),
                            TextButton(
                              onPressed: Session.clear,
                              child: const Text('Đăng nhập lại'),
                            ),
                          ],
                        ),
                ),
              ),
            )
          : data['user'] == null
          ? const AuthScreen()
          : Workspace(data: data),
    ),
  );
}
