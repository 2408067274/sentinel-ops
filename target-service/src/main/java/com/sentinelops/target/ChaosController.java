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

/**
 * 混沌故障控制接口（{@code /chaos}），提供故障状态查询、按故障编号注入以及全局状态重置能力。
 * 所有接口均需通过 {@code X-Chaos-Token} 请求头鉴权。
 */
@RestController
@RequestMapping("/chaos")
public class ChaosController {

    /** 集中式故障状态容器。 */
    private final ChaosState chaosState;
    /** 校验混沌控制请求所需的预共享令牌。 */
    private final String chaosToken;

    /**
     * 构造混沌控制控制器。
     *
     * @param chaosState 故障状态管理器
     * @param chaosToken 配置项 {@code sentinel.chaos.token} 注入的鉴权令牌
     */
    public ChaosController(
            ChaosState chaosState,
            @Value("${sentinel.chaos.token:sentinel-chaos-local}") String chaosToken) {
        this.chaosState = chaosState;
        this.chaosToken = chaosToken;
    }

    /**
     * 查询当前所有混沌故障的激活状态快照。
     *
     * @param token 请求头 {@code X-Chaos-Token}
     * @return 鉴权通过返回状态快照，否则返回 401
     */
    @GetMapping("/status")
    public ResponseEntity<Map<String, Object>> status(
            @RequestHeader(value = "X-Chaos-Token", required = false) String token) {
        if (!isAuthorized(token)) {
            return ResponseEntity.status(HttpStatus.UNAUTHORIZED).body(Map.of("error", "UNAUTHORIZED"));
        }
        return ResponseEntity.ok(chaosState.snapshot());
    }

    /**
     * 按 {@code faultId} 注入指定混沌故障（支持 F01、F02、F04、F07、F08、F09、F11）。
     *
     * @param faultId 故障标识符（不区分大小写）
     * @param token 请求头 {@code X-Chaos-Token}
     * @param params 可选故障参数（如 {@code durationSeconds}、{@code timeoutMs}、{@code mb}）
     * @return 注入结果与最新故障状态快照；未知故障返回 400
     */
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

    /**
     * 清除所有已激活的混沌故障并释放行锁与堆内存缓冲，恢复服务基线状态。
     *
     * @param token 请求头 {@code X-Chaos-Token}
     * @return 重置结果及重置后的状态快照
     */
    @PostMapping("/reset")
    public ResponseEntity<Map<String, Object>> reset(
            @RequestHeader(value = "X-Chaos-Token", required = false) String token) {
        if (!isAuthorized(token)) {
            return ResponseEntity.status(HttpStatus.UNAUTHORIZED).body(Map.of("error", "UNAUTHORIZED"));
        }
        chaosState.resetAll();
        return ResponseEntity.ok(Map.of("reset", true, "state", chaosState.snapshot()));
    }

    /**
     * 校验调用方提供的混沌控制令牌。
     *
     * @param provided 请求头携带的令牌字符串
     * @return 令牌非空且与配置一致时返回 {@code true}
     */
    private boolean isAuthorized(String provided) {
        if (provided == null || chaosToken == null || chaosToken.isBlank()) {
            return false;
        }
        // 使用常量时间比较（MessageDigest.isEqual）防止基于响应时延的令牌侧信道猜测
        return MessageDigest.isEqual(
                provided.getBytes(StandardCharsets.UTF_8),
                chaosToken.getBytes(StandardCharsets.UTF_8));
    }

    /**
     * 从请求体映射中安全读取整型参数，缺失或类型不匹配时回退默认值。
     *
     * @param params 请求参数映射
     * @param key 参数键名
     * @param defaultValue 默认整型值
     * @return 解析后的整型值或默认值
     */
    private int intParam(Map<String, Object> params, String key, int defaultValue) {
        if (params != null && params.get(key) instanceof Number n) {
            return n.intValue();
        }
        return defaultValue;
    }
}
