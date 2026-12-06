package com.industrial.defect;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.industrial.defect.controller.KeyboardInspectionController;
import com.industrial.defect.dto.keyboard.KeyboardInspectionResponse;
import com.industrial.defect.exception.GlobalExceptionHandler;
import com.industrial.defect.exception.KeyboardWorkerException;
import com.industrial.defect.repository.keyboard.KeyboardDefectRepository;
import com.industrial.defect.repository.keyboard.KeyboardInspectionRepository;
import com.industrial.defect.service.KeyboardAnalysisClient;
import com.industrial.defect.service.KeyboardInspectionService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

class KeyboardInspectionContractTests {
    private final UUID id = UUID.fromString("12345678-1234-5678-1234-567812345678");
    private KeyboardAnalysisClient worker;
    private MockMvc mvc;

    @BeforeEach
    void setUp() {
        worker = mock(KeyboardAnalysisClient.class);
        var inspections = mock(KeyboardInspectionRepository.class);
        var defects = mock(KeyboardDefectRepository.class);
        var service = new KeyboardInspectionService(inspections, defects, worker, new ObjectMapper());
        var controller = new KeyboardInspectionController(service, worker);
        mvc = MockMvcBuilders.standaloneSetup(controller)
                .setControllerAdvice(new GlobalExceptionHandler())
                .build();
    }

    @Test
    void responsePassesLocalizationAndPublicAssetRoutesThroughBackend() throws Exception {
        when(worker.analyze(any(byte[].class))).thenReturn(successfulWorkerResponse());
        when(worker.asset(id.toString(), "localization_debug.png")).thenReturn(new byte[]{1, 2, 3});

        mvc.perform(multipart("/api/keyboard-inspections")
                        .file(new MockMultipartFile("image", "keyboard.jpg", "image/jpeg", new byte[]{1, 2, 3})))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.localization.status").value("detected"))
                .andExpect(jsonPath("$.localization.coordinateSpace").value("source"))
                .andExpect(jsonPath("$.sourceImage.url").value("/api/keyboard-inspections/" + id + "/assets/source.png"))
                .andExpect(jsonPath("$.assets.localizationDebugImage").value("/api/keyboard-inspections/" + id + "/assets/localization_debug.png"));

        mvc.perform(get("/api/keyboard-inspections/" + id + "/assets/localization_debug.png"))
                .andExpect(status().isOk())
                .andExpect(content().contentType("image/png"))
                .andExpect(content().bytes(new byte[]{1, 2, 3}));
        verify(worker).asset(id.toString(), "localization_debug.png");
    }

    @Test
    void workerClientErrorsKeepStatusAndUseApiErrorEnvelope() throws Exception {
        when(worker.analyze(any(byte[].class))).thenThrow(new KeyboardWorkerException(
                HttpStatus.UNPROCESSABLE_ENTITY, "INVALID_IMAGE", "Invalid image bytes.", new RuntimeException()));

        mvc.perform(multipart("/api/keyboard-inspections")
                        .file(new MockMultipartFile("image", "keyboard.jpg", "image/jpeg", new byte[]{1, 2, 3})))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.success").value(false))
                .andExpect(jsonPath("$.error").value("INVALID_IMAGE"))
                .andExpect(jsonPath("$.message").value("Invalid image bytes."))
                .andExpect(jsonPath("$.timestamp").isNumber());
    }

    @Test
    void missingUploadPartIsBadRequestWithErrorEnvelope() throws Exception {
        mvc.perform(multipart("/api/keyboard-inspections"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.success").value(false))
                .andExpect(jsonPath("$.error").value("BAD_REQUEST"))
                .andExpect(jsonPath("$.message").isNotEmpty())
                .andExpect(jsonPath("$.timestamp").isNumber());
    }

    private KeyboardInspectionResponse successfulWorkerResponse() {
        var response = new KeyboardInspectionResponse();
        response.put("inspectionId", id.toString());
        response.put("success", true);
        response.put("status", "completed");
        response.put("hasDefect", false);
        response.put("sourceImage", Map.of("url", publicAsset("source.png"), "width", 120, "height", 80, "coordinateSpace", "source"));
        response.put("displayImage", Map.of("url", publicAsset("annotated.png"), "width", 120, "height", 80, "coordinateSpace", "source"));
        response.put("localization", Map.of(
                "status", "detected", "corners", List.of(
                        Map.of("label", "TL", "x", 1, "y", 1),
                        Map.of("label", "TR", "x", 100, "y", 1),
                        Map.of("label", "BR", "x", 100, "y", 70),
                        Map.of("label", "BL", "x", 1, "y", 70)), "coordinateSpace", "source",
                "confidence", 0.8, "confidenceMeaning", "opencv_geometric_heuristic",
                "rejectionReasons", List.of(), "source", "opencv", "elapsedMs", 2.0));
        response.put("keyboard", Map.of("detected", true, "confidence", 0.8, "layoutType", "custom"));
        response.put("defects", List.of());
        response.put("summary", Map.of("defectCount", 0, "needsReview", false, "reasons", List.of()));
        response.put("processing", Map.of("preprocessingMs", 1.0, "inferenceMs", 2.0, "postprocessingMs", 1.0, "totalMs", 4.0));
        response.put("assets", Map.of(
                "annotatedImage", publicAsset("annotated.png"),
                "rectifiedKeyboardImage", publicAsset("rectified.png"),
                "localizationDebugImage", publicAsset("localization_debug.png"),
                "keyGridDebugImage", publicAsset("key_grid_debug.png")));
        return response;
    }

    private String publicAsset(String filename) {
        return "/api/keyboard-inspections/" + id + "/assets/" + filename;
    }
}
