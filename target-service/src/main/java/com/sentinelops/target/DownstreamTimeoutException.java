package com.sentinelops.target;

public class DownstreamTimeoutException extends RuntimeException {
    public DownstreamTimeoutException(String message) {
        super(message);
    }
}
