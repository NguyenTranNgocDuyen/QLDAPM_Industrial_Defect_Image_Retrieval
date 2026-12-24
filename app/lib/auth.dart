import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'core/services/google_login.dart';
import 'package:flutter/services.dart';
import 'core/services/session.dart';
import 'visuals.dart';

class AuthScreen extends StatefulWidget {
  const AuthScreen({super.key});
  @override
  State<AuthScreen> createState() => _AuthScreenState();
}

class _AuthScreenState extends State<AuthScreen> {
  final email = TextEditingController(),
      password = TextEditingController(),
      name = TextEditingController(),
      code = TextEditingController();
  String mode = 'login', message = '';
  bool busy = false, success = false;
  String? challenge, resetToken;
  DateTime? nextResend;
  int get seconds {
    final remaining =
        nextResend?.difference(DateTime.now()).inMilliseconds ?? 0;
    return remaining > 0 ? (remaining / 1000).ceil() : 0;
  }

  Timer? timer;
  bool get login => mode == 'login';
  bool get reset => mode == 'reset';
  bool get verify => challenge != null;
  bool get setPassword => resetToken != null;
  @override
  void dispose() {
    timer?.cancel();
    for (final c in [email, password, name, code]) {
      c.dispose();
    }
    super.dispose();
  }

  void go(String next) {
    timer?.cancel();
    setState(() {
      mode = next;
      message = '';
      success = false;
      challenge = null;
      resetToken = null;
      nextResend = null;
      password.clear();
      code.clear();
    });
  }

  Future<void> submit({bool resend = false}) async {
    if (busy) return;
    FocusManager.instance.primaryFocus?.unfocus();
    setState(() {
      busy = true;
      message = '';
      success = false;
    });
    try {
      final address = email.text.trim();
      if (!RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(address)) {
        throw const ApiError('Vui lòng nhập đúng địa chỉ email.');
      }
      if ((!reset || setPassword) && password.text.length < 6) {
        throw const ApiError('Mật khẩu cần ít nhất 6 ký tự.');
      }
      if (login) {
        await Session.login(address, password.text);
        return;
      }
      if (setPassword) {
        await Session.api('/auth/reset-password', {
          'email': address,
          'resetToken': resetToken,
          'password': password.text,
        });
        if (mounted) complete('Đã đặt lại mật khẩu.');
        return;
      }
      if (!verify || resend) {
        if (!reset && name.text.trim().isEmpty) {
          throw const ApiError('Vui lòng nhập họ tên.');
        }
        final result = await Session.api(
          resend
              ? '/auth/resend-otp'
              : reset
              ? '/auth/forgot-password'
              : '/auth/register',
          {
            'email': address,
            'purpose': mode,
            if (!reset) ...{'name': name.text, 'password': password.text},
          },
        );
        if (!mounted) return;
        challenge = result['id'];
        code.clear();
        nextResend = DateTime.now().add(const Duration(seconds: 60));
        timer?.cancel();
        timer = Timer.periodic(const Duration(seconds: 1), (t) {
          if (!mounted || seconds == 0) t.cancel();
          if (mounted) setState(() {});
        });
      } else {
        if (!RegExp(r'^\d{6}$').hasMatch(code.text.trim())) {
          throw const ApiError('Vui lòng nhập đủ 6 chữ số.');
        }
        final result = await Session.api(
          reset ? '/auth/verify-reset-otp' : '/auth/verify-otp',
          {'email': address, 'code': code.text.trim(), 'id': challenge},
        );
        if (!mounted) return;
        if (reset) {
          final token = result['resetToken'];
          if (token is! String || token.isEmpty) {
            throw const ApiError(
              'Không thể xác nhận mã. Vui lòng yêu cầu mã mới.',
            );
          }
          timer?.cancel();
          nextResend = null;
          challenge = null;
          code.clear();
          resetToken = token;
        } else {
          final verifiedPassword = password.text;
          complete('Đã xác minh tài khoản.');
          await Session.login(address, verifiedPassword);
        }
      }
    } catch (e) {
      message = e is ApiError
          ? e.message
          : 'Không lưu được phiên. Vui lòng thử lại.';
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  void complete(String done) {
    go('login');
    success = true;
    message = '$done Hãy đăng nhập.';
  }

  Future<void> googleLogin() async {
    if (busy) return;
    FocusManager.instance.primaryFocus?.unfocus();
    setState(() {
      busy = true;
      message = '';
      success = false;
    });
    try {
      await GoogleLogin.login();
    } catch (error) {
      if (mounted) {
        message = error is ApiError
            ? error.message
            : 'Không thể đăng nhập Google. Vui lòng thử lại.';
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final wide = MediaQuery.sizeOf(context).width >= 850;
    final form = ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 400),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          if (!wide) ...[
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 8),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(22),
                gradient: const LinearGradient(
                  colors: [Color(0xffe5faf3), Color(0xffe3f1ff)],
                ),
              ),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  const Brand(),
                  const SizedBox(width: 10),
                  Flexible(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 148),
                      child: illustration(),
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 22),
          ],
          Text(
            setPassword
                ? 'Đặt lại mật khẩu'
                : verify
                ? 'Xác minh email'
                : login
                ? 'Đăng nhập'
                : reset
                ? 'Quên mật khẩu'
                : 'Tạo tài khoản',
            style: heading.copyWith(fontSize: 30),
          ),
          small,
          Text(
            setPassword
                ? 'Email đã được xác minh. Hãy đặt mật khẩu mới trong vòng 5 phút.'
                : verify
                ? 'Nếu email hợp lệ, mã gồm 6 chữ số sẽ được gửi tới ${email.text.trim()}. Mã có hiệu lực 5 phút.'
                : login
                ? 'Sử dụng email để vào không gian làm việc.'
                : reset
                ? 'Nhập email đã đăng ký để nhận mã xác minh.'
                : 'Xác minh email để gửi đơn đăng ký cửa hàng hoặc được mời làm nhân viên.',
            style: note,
          ),
          const SizedBox(height: 26),
          if (!verify && !setPassword) ...[
            if (!login && !reset) ...[
              Input(name, 'Họ và tên', Icons.person_outline),
              gap,
            ],
            Input(
              email,
              'Email',
              Icons.alternate_email,
              type: TextInputType.emailAddress,
              autofillHints: const [AutofillHints.email],
              submit: reset ? (_) => submit() : null,
            ),
          ] else if (verify)
            Input(
              code,
              'Mã xác minh',
              Icons.pin_outlined,
              type: TextInputType.number,
              autofillHints: const [AutofillHints.oneTimeCode],
              inputFormatters: [
                FilteringTextInputFormatter.digitsOnly,
                LengthLimitingTextInputFormatter(6),
              ],
              submit: (_) => submit(),
            ),
          if ((!verify && !reset) || setPassword) ...[
            if (!setPassword) gap,
            Input(
              password,
              reset
                  ? 'Mật khẩu mới'
                  : login
                  ? 'Mật khẩu'
                  : 'Mật khẩu (từ 6 ký tự)',
              Icons.lock_outline,
              secret: true,
              autofillHints: [
                login ? AutofillHints.password : AutofillHints.newPassword,
              ],
              submit: (_) => submit(),
            ),
          ],
          if (login)
            Align(
              alignment: Alignment.centerRight,
              child: TextButton(
                onPressed: busy ? null : () => go('reset'),
                child: const Text('Quên mật khẩu?'),
              ),
            )
          else
            gap,
          if (message.isNotEmpty) ...[
            Text(
              message,
              style: TextStyle(
                color: success ? teal : Theme.of(context).colorScheme.error,
              ),
            ),
            gap,
          ],
          FilledButton(
            onPressed: busy ? null : () => submit(),
            child: busy
                ? const SizedBox.square(
                    dimension: 20,
                    child: CircularProgressIndicator(
                      strokeWidth: 2,
                      color: teal,
                      semanticsLabel: 'Đang xử lý',
                    ),
                  )
                : Text(
                    setPassword
                        ? 'Lưu mật khẩu mới'
                        : verify
                        ? (reset ? 'Xác minh mã' : 'Xác nhận')
                        : login
                        ? 'Đăng nhập'
                        : reset
                        ? 'Gửi mã xác minh'
                        : 'Đăng ký',
                  ),
          ),
          if (!verify &&
              !reset &&
              !kIsWeb &&
              defaultTargetPlatform == TargetPlatform.android) ...[
            gap,
            OutlinedButton.icon(
              onPressed: busy ? null : googleLogin,
              icon: const Icon(Icons.account_circle_outlined),
              label: const Text('Tiếp tục với Google'),
            ),
          ],
          if (verify)
            TextButton(
              onPressed: busy || seconds > 0
                  ? null
                  : () => submit(resend: true),
              child: Text(
                seconds > 0 ? 'Gửi lại sau ${seconds}s' : 'Gửi lại mã',
              ),
            ),
          gap,
          Wrap(
            alignment: WrapAlignment.center,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              if (login) const Text('Chưa có tài khoản?', style: note),
              if (setPassword)
                TextButton(
                  onPressed: busy ? null : () => go('reset'),
                  child: const Text('Yêu cầu mã mới'),
                ),
              TextButton(
                onPressed: busy ? null : () => go(login ? 'register' : 'login'),
                child: Text(login ? 'Đăng ký' : 'Quay lại đăng nhập'),
              ),
            ],
          ),
        ],
      ),
    );
    return Scaffold(
      backgroundColor: Colors.white,
      body: SafeArea(
        child: Row(
          children: [
            if (wide)
              Expanded(
                child: Container(
                  margin: const EdgeInsets.all(22),
                  padding: const EdgeInsets.all(38),
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(30),
                    gradient: const LinearGradient(
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                      colors: [Color(0xffe5faf3), Color(0xffe3f1ff)],
                    ),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Brand(),
                      Expanded(
                        child: Center(
                          child: ConstrainedBox(
                            constraints: const BoxConstraints(maxWidth: 510),
                            child: illustration(),
                          ),
                        ),
                      ),
                      if (MediaQuery.sizeOf(context).height > 530) ...[
                        Text(
                          'Kiểm tra thiết bị,\nquản lý cửa hàng.',
                          style: heading.copyWith(fontSize: 36, height: 1.18),
                        ),
                        gap,
                        const Text(
                          'Theo dõi kết quả từng lượt kiểm tra điện thoại và bàn phím cùng đội ngũ của bạn.',
                          style: note,
                        ),
                        gap,
                      ],
                    ],
                  ),
                ),
              ),
            Expanded(
              child: Center(
                child: SingleChildScrollView(
                  padding: EdgeInsets.all(wide ? 38 : 24),
                  child: form,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
