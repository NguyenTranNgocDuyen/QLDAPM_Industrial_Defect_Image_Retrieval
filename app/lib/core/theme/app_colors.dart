import 'package:flutter/material.dart';

abstract class AppColors {
  static const canvas = Color(0xffF5F8FB),
      surface = Colors.white,
      tint = Color(0xffEBF6F5);
  static const line = Color(0xffDCE6ED), subtle = Color(0xffE7EEF2);
  static const ink = Color(0xff142D42),
      secondary = Color(0xff4F6478),
      muted = Color(0xff657889);
  static const accent = Color(0xff007D75),
      accentSoft = Color(0xffDBF5EF),
      deep = Color(0xff006960);
  static const statusPass = Color(0xff08865F),
      statusWarning = Color(0xffBD670B),
      statusFail = Color(0xffCC3B50);
  static const defectMinor = statusPass,
      defectModerate = statusWarning,
      defectCritical = statusFail;
}
