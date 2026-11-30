package com.sentinelops.target;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.LinkedHashMap;
import java.util.Map;

@RestController
@RequestMapping("/chaos")
public class ChaosController {

    private final ChaosState chaosState;
    private final String chaosToken;

    public ChaosController(
            ChaosState chaosState,
            @Value("${sentinel.chaos.token:sentinel-chaos-local}") String chaosToken) {
        this.chaosState = chaosState;
        this.chaosToken = chaosToken;
    }

    @GetMapping("/status")
    public ResponseEntity<Map<String, Object>> status(
            @RequestHeader(value = "X-Chaos-Token", required = false) String token) {
        if (!isAuthorized(token)) {
            return ResponseEntity.status(HttpStatus.UNAUTHORIZED).body(Map.of("error", "UNAUTHORIZED"));
        }
        return ResponseEntity.ok(chaosState.snapshot());
    }

    @PostMapping("/inject/{faultId}")
    public ResponseEntity<Map<String, Object>> inject(
            @PathVariable String faultId,
            @RequestHeader(value = "X-Chaos-Token", required = false) String token,
            @RequestBody(required = false) Map<String, Object> params) {
        if (!isAuthorized(token)) {
            return ResponseEntity.status(HttpStatus.UNAUTHORIZED).body(Map.of("error", "UNAUTHORIZED"));
        }

        String normalized = faultId.toUpperCase();
        switch (normalized) {
            case "F01" -> chaosState.enableSlowSql();
            case "F02" -> {
                int duration = intParam(params, "durationSeconds", 60);
                chaosState.startRowLock(duration);
            }
            case "F04" -> chaosState.enableCacheStampede();
            case "F07" -> chaosState.enableDownstreamTimeout();
            case "F08" -> {
                int timeoutMs = intParam(params, "timeoutMs", 50);
                chaosState.enableBadConfigTimeout(timeoutMs);
            }
            case "F09" -> {
                int mb = intParam(params, "mb", 64);
                chaosState.allocateMemoryPressure(mb);
            }
            case "F11" -> chaosState.enableLogPromptInjection();
            default -> {
                return ResponseEntity.badRequest().body(Map.of("error", "UNKNOWN_FAULT_ID", "faultId", normalized));
            }
        }

        Map<String, Object> body = new LinkedHashMap<>();
        body.put("injected", normalized);
        body.put("state", chaosState.snapshot());
        return ResponseEntity.ok(body);
    }

    @PostMapping("/reset")
    public ResponseEntity<Map<String, Object>> reset(
            @RequestHeader(value = "X-Chaos-Token", required = false) String token) {
        if (!isAuthorized(token)) {
            return ResponseEntity.status(HttpStatus.UNAUTHORIZED).body(Map.of("error", "UNAUTHORIZED"));
        }
        chaosState.resetAll();
        return ResponseEntity.ok(Map.of("reset", true, "state", chaosState.snapshot()));
    }

    private boolean isAuthorized(String provided) {
        if (provided == null || chaosToken == null || chaosToken.isBlank()) {
            return false;
        }
        return MessageDigest.isEqual(
                provided.getBytes(StandardCharsets.UTF_8),
                chaosToken.getBytes(StandardCharsets.UTF_8));
    }

    private int intParam(Map<String, Object> params, String key, int defaultValue) {
        if (params != null && params.get(key) instanceof Number n) {
            return n.intValue();
        }
        return defaultValue;
    }
}
