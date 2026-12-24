import 'package:flutter/material.dart';
import 'app_colors.dart';
import 'defect_theme_ext.dart';

abstract class AppTheme {
  static ThemeData get lightTheme {
    final scheme = ColorScheme.fromSeed(
      seedColor: AppColors.accent,
      primary: AppColors.accent,
      surface: Colors.white,
      onSurface: AppColors.ink,
      secondaryContainer: AppColors.accentSoft,
      error: AppColors.statusFail,
    );
    const radius = BorderRadius.all(Radius.circular(14));
    const border = OutlineInputBorder(
      borderRadius: radius,
      borderSide: BorderSide(color: AppColors.line),
    );
    return ThemeData(
      useMaterial3: true,
      colorScheme: scheme,
      scaffoldBackgroundColor: AppColors.canvas,
      extensions: const [DefectThemeExtension.light],
      appBarTheme: const AppBarTheme(
        backgroundColor: AppColors.surface,
        scrolledUnderElevation: 0,
        centerTitle: false,
        titleTextStyle: TextStyle(
          fontSize: 18,
          color: AppColors.ink,
          fontWeight: FontWeight.w700,
        ),
      ),
      cardTheme: const CardThemeData(
        elevation: 0,
        margin: EdgeInsets.zero,
        color: Colors.white,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.all(Radius.circular(20)),
          side: BorderSide(color: AppColors.line),
        ),
      ),
      dividerColor: AppColors.line,
      dividerTheme: const DividerThemeData(space: 1, color: AppColors.subtle),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          shape: const RoundedRectangleBorder(borderRadius: radius),
          minimumSize: const Size(60, 48),
          textStyle: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15),
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          shape: const RoundedRectangleBorder(borderRadius: radius),
          side: const BorderSide(color: AppColors.line),
          minimumSize: const Size(60, 48),
        ),
      ),
      navigationBarTheme: const NavigationBarThemeData(
        backgroundColor: Colors.white,
        height: 72,
        indicatorColor: AppColors.accentSoft,
      ),
      inputDecorationTheme: const InputDecorationTheme(
        filled: true,
        fillColor: Colors.white,
        border: border,
        enabledBorder: border,
        focusedBorder: OutlineInputBorder(
          borderRadius: radius,
          borderSide: BorderSide(color: AppColors.accent, width: 1.6),
        ),
        prefixIconColor: AppColors.secondary,
        labelStyle: TextStyle(fontSize: 14, color: AppColors.secondary),
      ),
      snackBarTheme: const SnackBarThemeData(
        behavior: SnackBarBehavior.floating,
      ),
    );
  }
}
