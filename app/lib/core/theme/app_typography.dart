import 'package:flutter/material.dart';

import 'app_colors.dart';

abstract class AppTypography {
  // Heading & Action labels
  static TextStyle get titleLarge => const TextStyle(
    fontSize: 18,
    fontWeight: FontWeight.w700,
    letterSpacing: -0.2,
    color: AppColors.ink,
  );

  static TextStyle get titleMedium => const TextStyle(
    fontSize: 15,
    fontWeight: FontWeight.w600,
    letterSpacing: -0.1,
    color: AppColors.ink,
  );

  static TextStyle get labelCaps => const TextStyle(
    fontSize: 11,
    fontWeight: FontWeight.w700,
    letterSpacing: 0.8,
    color: AppColors.secondary,
  );

  static TextStyle get bodyMedium => const TextStyle(
    fontSize: 13,
    fontWeight: FontWeight.w400,
    color: AppColors.ink,
  );

  // Precision metrics & coordinates
  static TextStyle get monoLarge => const TextStyle(
    fontFamily: "monospace",
    fontSize: 16,
    fontWeight: FontWeight.w700,
    letterSpacing: -0.2,
    color: AppColors.ink,
  );

  static TextStyle get monoMetric => const TextStyle(
    fontFamily: "monospace",
    fontSize: 12,
    fontWeight: FontWeight.w600,
    letterSpacing: -0.1,
    color: AppColors.ink,
  );

  static TextStyle get monoSmall => const TextStyle(
    fontFamily: "monospace",
    fontSize: 10,
    fontWeight: FontWeight.w500,
    color: AppColors.secondary,
  );
}
