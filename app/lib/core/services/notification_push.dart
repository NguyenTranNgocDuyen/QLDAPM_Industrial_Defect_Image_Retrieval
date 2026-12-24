import 'dart:async';

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../request_id.dart';
import 'session.dart';

class AndroidNotificationPush {
  AndroidNotificationPush({
    required this.account,
    required this.store,
    required this.onOpen,
    required this.onPreview,
  });

  static const _storage = FlutterSecureStorage();
  static const _installationKey = 'defect.push.installation';
  static const _permissionPromptKey = 'defect.push.permissionPrompted';
  static final change = ValueNotifier<int>(0);

  final String account;
  final String store;
  final void Function(String? receiptNotice) onOpen;
  final void Function(String title, String body, String? receiptNotice)
  onPreview;

  String? receiptNotice(RemoteMessage message) =>
      message.data['receipt'] is String
      ? message.data['notice'] as String?
      : null;
  final _subscriptions = <StreamSubscription<dynamic>>[];
  FirebaseMessaging? _messaging;
  String? _installation;
  bool _stopped = false;
  bool _ready = false;
  Future<void> _writes = Future.value();

  bool get _isCurrent =>
      Session.state.value?['user']?['id'] == account &&
      Session.state.value?['store']?['id'] == store;

  bool _accepts(RemoteMessage message) =>
      !_stopped &&
      _isCurrent &&
      message.data['recipient'] == account &&
      message.data['store'] == store;

  Future<void> start() async {
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) {
      return;
    }
    try {
      if (Firebase.apps.isEmpty) await Firebase.initializeApp();
      final messaging = FirebaseMessaging.instance;
      if (!await messaging.isSupported() || _stopped || !_isCurrent) return;
      final installation = await _storage.read(key: _installationKey);
      _installation = installation ?? newRequestId();
      if (installation == null) {
        await _storage.write(key: _installationKey, value: _installation);
      }
      if (_stopped || !_isCurrent) return;
      _messaging = messaging;
      _subscriptions.addAll([
        messaging.onRegistered.listen(
          (fid) => unawaited(_register(fid)),
          onError: (Object _) =>
              debugPrint('Defect push registration unavailable'),
        ),
        FirebaseMessaging.onMessage.listen((message) {
          if (!_accepts(message)) return;
          change.value++;
          final notification = message.notification;
          if (notification != null) {
            onPreview(
              notification.title ?? 'Defect',
              notification.body ?? '',
              receiptNotice(message),
            );
          }
        }),
        FirebaseMessaging.onMessageOpenedApp.listen((message) {
          if (_accepts(message)) onOpen(receiptNotice(message));
        }),
      ]);
      final initialMessage = await messaging.getInitialMessage();
      if (initialMessage != null && _accepts(initialMessage)) {
        onOpen(receiptNotice(initialMessage));
      }
      if (_stopped || !_isCurrent) return;
      final settings = await messaging.getNotificationSettings();
      if (settings.authorizationStatus != AuthorizationStatus.authorized &&
          await _storage.read(key: _permissionPromptKey) == null &&
          !_stopped &&
          _isCurrent) {
        await _storage.write(key: _permissionPromptKey, value: 'true');
        await messaging.requestPermission();
      }
      _ready = true;
      await sync();
    } catch (_) {
      debugPrint('Defect Android push unavailable');
    }
  }

  Future<void> sync() async {
    final messaging = _messaging;
    if (messaging == null || !_ready || _stopped || !_isCurrent) return;
    try {
      final settings = await messaging.getNotificationSettings();
      if (_stopped || !_isCurrent) return;
      if (settings.authorizationStatus == AuthorizationStatus.authorized) {
        await messaging.register();
      } else if (settings.authorizationStatus == AuthorizationStatus.denied) {
        await _writes;
        await _removeRegistration();
      }
    } catch (_) {
      debugPrint('Defect push sync unavailable');
    }
  }

  Future<void> _register(String fid) {
    _writes = _writes.then((_) async {
      try {
        final settings = await _messaging?.getNotificationSettings();
        if (_stopped ||
            !_isCurrent ||
            _installation == null ||
            settings?.authorizationStatus != AuthorizationStatus.authorized) {
          return;
        }
        await Session.api('/notifications/devices/$_installation', {
          'fid': fid,
        });
      } catch (_) {
        debugPrint('Defect push registration will retry on resume');
      }
    });
    return _writes;
  }

  Future<void> _removeRegistration() async {
    if (!_isCurrent || _installation == null) return;
    await Session.api('/notifications/devices/$_installation', null, 'DELETE');
  }

  Future<void> detach() async {
    dispose();
    try {
      await _writes;
      await _removeRegistration();
    } catch (_) {
      // Closing the server session also prevents sends to this registration.
    }
  }

  void dispose() {
    _stopped = true;
    for (final subscription in _subscriptions) {
      unawaited(subscription.cancel());
    }
    _subscriptions.clear();
  }
}
