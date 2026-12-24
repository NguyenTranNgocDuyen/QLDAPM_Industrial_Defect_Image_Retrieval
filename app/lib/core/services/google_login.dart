import 'package:google_sign_in/google_sign_in.dart';
import 'session.dart';

abstract final class GoogleLogin {
  static Future<void>? _initialization;

  static Future<void> _initialize() async {
    final providers = await Session.api('/auth/providers');
    final clientId = providers['google']?['serverClientId'] as String?;
    if (clientId == null || clientId.isEmpty) {
      throw const ApiError('Đăng nhập Google chưa được cấu hình.');
    }
    await GoogleSignIn.instance.initialize(serverClientId: clientId);
  }

  static Future<bool> login() async {
    try {
      final initialization = _initialization ??= _initialize();
      try {
        await initialization;
      } catch (_) {
        _initialization = null;
        rethrow;
      }
      final account = await GoogleSignIn.instance.authenticate();
      final idToken = account.authentication.idToken;
      if (idToken == null) {
        throw const ApiError(
          'Google chưa cấp thông tin đăng nhập. Vui lòng thử lại.',
        );
      }
      final data = await Session.api('/auth/google', {'idToken': idToken});
      await Session.accept(Map<String, dynamic>.from(data));
      return true;
    } on GoogleSignInException catch (error) {
      if (error.code == GoogleSignInExceptionCode.canceled) return false;
      if (error.code == GoogleSignInExceptionCode.clientConfigurationError) {
        throw const ApiError(
          'Đăng nhập Google chưa sẵn sàng trên phiên bản ứng dụng này.',
        );
      }
      throw const ApiError('Không thể đăng nhập Google. Vui lòng thử lại.');
    }
  }
}
