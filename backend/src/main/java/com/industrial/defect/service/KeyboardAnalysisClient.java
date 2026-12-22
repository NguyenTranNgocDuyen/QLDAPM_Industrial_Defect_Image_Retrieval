package com.industrial.defect.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.industrial.defect.dto.ApiErrorResponse;
import com.industrial.defect.dto.keyboard.KeyboardInspectionResponse;
import com.industrial.defect.exception.KeyboardWorkerException;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientResponseException;

@Component
public class KeyboardAnalysisClient {
    private final RestClient client;
    private final ObjectMapper mapper;

    public KeyboardAnalysisClient(@Value("${keyboard.service.url}") String url,
                                  @Value("${keyboard.service.connect-timeout-ms:5000}") int connect,
                                  @Value("${keyboard.service.read-timeout-ms:300000}") int read,
                                  ObjectMapper mapper) {
        var factory = new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(connect);
        factory.setReadTimeout(read);
        this.client = RestClient.builder().baseUrl(url).requestFactory(factory).build();
        this.mapper = mapper;
    }

    public KeyboardInspectionResponse analyze(byte[] image) {
        try {
            var response = client.post().uri("/analyze").contentType(MediaType.APPLICATION_OCTET_STREAM)
                    .body(image).retrieve().body(KeyboardInspectionResponse.class);
            if (response == null || response.get("status") == null) {
                throw new IllegalStateException("Keyboard worker returned an incomplete response.");
            }
            return response;
        } catch (RestClientResponseException ex) {
            ApiErrorResponse error = parseError(ex);
            throw new KeyboardWorkerException(ex.getStatusCode(), error.getError(), error.getMessage(), ex);
        }
    }

    private ApiErrorResponse parseError(RestClientResponseException ex) {
        try {
            ApiErrorResponse error = mapper.readValue(ex.getResponseBodyAsByteArray(), ApiErrorResponse.class);
            if (error.getError() != null && error.getMessage() != null) return error;
        } catch (Exception ignored) {
            // Keep the downstream status while replacing an unknown body with a safe error envelope.
        }
        return new ApiErrorResponse("PROCESSING_ERROR", "Keyboard worker rejected or failed to process the request.");
    }

    public byte[] asset(String id, String name) {
        return client.get().uri("/api/keyboard-assets/{id}/{name}", id, name)
                .retrieve().body(byte[].class);
    }
}
