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
  final String? author, created, deviceName;
  final String status;
  final bool hasDefect;
  final bool needsReview;
  final String? sourceImageUrl;
  final String? imageUrl;
  final String? annotatedImageUrl;
  final String? referenceImageUrl;
  final String? analysisProvider;
  final String? rectifiedKeyboardImageUrl;
  final String? localizationDebugImageUrl;
  final String? keyGridDebugImageUrl;
  final KeyboardLocalizationResult? localization;
  final List<String> reasons;
  final List<Map<String, dynamic>> defects;

  const KeyboardInspectionResult({
    required this.inspectionId,
    this.author,
    this.created,
    this.deviceName,
    required this.status,
    required this.hasDefect,
    required this.needsReview,
    this.sourceImageUrl,
    this.imageUrl,
    this.annotatedImageUrl,
    this.referenceImageUrl,
    this.analysisProvider,
    this.rectifiedKeyboardImageUrl,
    this.localizationDebugImageUrl,
    this.keyGridDebugImageUrl,
    this.localization,
    required this.reasons,
    required this.defects,
  });

  static List<String> geminiErrorCodes(Iterable<String> reasons) {
    // Older results stored the HTTP status inside the error message.
    final http503 = RegExp(r'\bHTTP 503\b');
    return reasons.any(
          (reason) => reason.trim() == '503' || http503.hasMatch(reason),
        )
        ? const ['503']
        : const [];
  }

  factory KeyboardInspectionResult.fromJson(Map<String, dynamic> json) {
    final summary = (json['summary'] as Map?)?.cast<String, dynamic>() ?? {};
    final display =
        (json['displayImage'] as Map?)?.cast<String, dynamic>() ?? {};
    final source = (json['sourceImage'] as Map?)?.cast<String, dynamic>() ?? {};
    final assets = (json['assets'] as Map?)?.cast<String, dynamic>() ?? {};
    final rawLocalization = (json['localization'] as Map?)
        ?.cast<String, dynamic>();
    final status = json['status'] as String? ?? 'processing_error';
    final analysisProvider = (json['analysis'] as Map?)?['provider'] as String?;
    final reasons = ((summary['reasons'] as List?) ?? [])
        .map((value) => '$value')
        .toList();
    return KeyboardInspectionResult(
      author: json['author'],
      created: json['createdAt'],
      deviceName: json['deviceInfo'] as String?,
      inspectionId: json['inspectionId'] as String? ?? '',
      status: status,
      hasDefect: json['hasDefect'] == true,
      needsReview: summary['needsReview'] == true,
      sourceImageUrl: source['url'] as String?,
      imageUrl: display['url'] as String?,
      annotatedImageUrl: assets['annotatedImage'] as String?,
      referenceImageUrl: assets['referenceImage'] as String?,
      analysisProvider: analysisProvider,
      rectifiedKeyboardImageUrl: assets['rectifiedKeyboardImage'] as String?,
      localizationDebugImageUrl: assets['localizationDebugImage'] as String?,
      keyGridDebugImageUrl: assets['keyGridDebugImage'] as String?,
      localization: rawLocalization == null
          ? null
          : KeyboardLocalizationResult.fromJson(rawLocalization),
      reasons: status == 'processing_error' && analysisProvider == 'gemini'
          ? geminiErrorCodes(reasons)
          : reasons,
      defects: ((json['defects'] as List?) ?? [])
          .map((value) => (value as Map).cast<String, dynamic>())
          .toList(),
    );
  }
}
