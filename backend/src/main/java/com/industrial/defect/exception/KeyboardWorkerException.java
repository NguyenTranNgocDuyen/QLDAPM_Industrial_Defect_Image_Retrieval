package com.industrial.defect.exception;

import org.springframework.http.HttpStatusCode;

public class KeyboardWorkerException extends RuntimeException {
    private final HttpStatusCode statusCode;
    private final String errorCode;

    public KeyboardWorkerException(HttpStatusCode statusCode, String errorCode, String message, Throwable cause) {
        super(message, cause);
        this.statusCode = statusCode;
        this.errorCode = errorCode;
    }

    public HttpStatusCode getStatusCode() { return statusCode; }
    public String getErrorCode() { return errorCode; }
}
