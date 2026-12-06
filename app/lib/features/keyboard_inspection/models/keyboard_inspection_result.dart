class KeyboardCorner {
  final String label;
  final double x;
  final double y;

  const KeyboardCorner({required this.label, required this.x, required this.y});

  factory KeyboardCorner.fromJson(Map<String, dynamic> json) => KeyboardCorner(
    label: json['label'] as String,
    x: (json['x'] as num).toDouble(),
    y: (json['y'] as num).toDouble(),
  );
}

class KeyboardLocalizationResult {
  final String status;
  final List<KeyboardCorner>? corners;
  final String coordinateSpace;
  final double confidence;
  final String confidenceMeaning;
  final List<String> rejectionReasons;
  final String source;
  final double elapsedMs;

  const KeyboardLocalizationResult({
    required this.status,
    required this.corners,
    required this.coordinateSpace,
    required this.confidence,
    required this.confidenceMeaning,
    required this.rejectionReasons,
    required this.source,
    required this.elapsedMs,
  });

  factory KeyboardLocalizationResult.fromJson(Map<String, dynamic> json) {
    final rawCorners = json['corners'] as List?;
    return KeyboardLocalizationResult(
      status: json['status'] as String? ?? 'insufficient_evidence',
      corners: rawCorners
          ?.map(
            (value) =>
                KeyboardCorner.fromJson((value as Map).cast<String, dynamic>()),
          )
          .toList(),
      coordinateSpace: json['coordinateSpace'] as String? ?? 'source',
      confidence: (json['confidence'] as num?)?.toDouble() ?? 0,
      confidenceMeaning:
          json['confidenceMeaning'] as String? ?? 'not_available',
      rejectionReasons: ((json['rejectionReasons'] as List?) ?? [])
          .map((value) => '$value')
          .toList(),
      source: json['source'] as String? ?? 'not_run',
      elapsedMs: (json['elapsedMs'] as num?)?.toDouble() ?? 0,
    );
  }
}

class KeyboardInspectionResult {
  final String inspectionId;
  final String status;
  final bool hasDefect;
  final bool needsReview;
  final String? sourceImageUrl;
  final String? imageUrl;
  final String? annotatedImageUrl;
  final String? rectifiedKeyboardImageUrl;
  final String? localizationDebugImageUrl;
  final String? keyGridDebugImageUrl;
  final KeyboardLocalizationResult? localization;
  final List<String> reasons;
  final List<Map<String, dynamic>> defects;

  const KeyboardInspectionResult({
    required this.inspectionId,
    required this.status,
    required this.hasDefect,
    required this.needsReview,
    this.sourceImageUrl,
    this.imageUrl,
    this.annotatedImageUrl,
    this.rectifiedKeyboardImageUrl,
    this.localizationDebugImageUrl,
    this.keyGridDebugImageUrl,
    this.localization,
    required this.reasons,
    required this.defects,
  });

  factory KeyboardInspectionResult.fromJson(Map<String, dynamic> json) {
    final summary = (json['summary'] as Map?)?.cast<String, dynamic>() ?? {};
    final display =
        (json['displayImage'] as Map?)?.cast<String, dynamic>() ?? {};
    final source = (json['sourceImage'] as Map?)?.cast<String, dynamic>() ?? {};
    final assets = (json['assets'] as Map?)?.cast<String, dynamic>() ?? {};
    final rawLocalization = (json['localization'] as Map?)
        ?.cast<String, dynamic>();
    return KeyboardInspectionResult(
      inspectionId: json['inspectionId'] as String? ?? '',
      status: json['status'] as String? ?? 'processing_error',
      hasDefect: json['hasDefect'] == true,
      needsReview: summary['needsReview'] == true,
      sourceImageUrl: source['url'] as String?,
      imageUrl: display['url'] as String?,
      annotatedImageUrl: assets['annotatedImage'] as String?,
      rectifiedKeyboardImageUrl: assets['rectifiedKeyboardImage'] as String?,
      localizationDebugImageUrl: assets['localizationDebugImage'] as String?,
      keyGridDebugImageUrl: assets['keyGridDebugImage'] as String?,
      localization: rawLocalization == null
          ? null
          : KeyboardLocalizationResult.fromJson(rawLocalization),
      reasons: ((summary['reasons'] as List?) ?? [])
          .map((value) => '$value')
          .toList(),
      defects: ((json['defects'] as List?) ?? [])
          .map((value) => (value as Map).cast<String, dynamic>())
          .toList(),
    );
  }
}
