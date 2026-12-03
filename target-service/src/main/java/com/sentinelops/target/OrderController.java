package com.sentinelops.target;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.dao.DataAccessException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * 订单与商品业务 HTTP 控制器（{@code /api}），对外暴露商品查询、订单检索与下单接口，
 * 并通过局部异常处理器返回携带 {@code traceId} 的标准错误响应。
 */
@RestController
@RequestMapping("/api")
public class OrderController {

    private static final Logger log = LoggerFactory.getLogger(OrderController.class);
    private final OrderService orderService;

    /**
     * 构造订单业务控制器。
     *
     * @param orderService 核心订单业务服务
     */
    public OrderController(OrderService orderService) {
        this.orderService = orderService;
    }

    /**
     * 按商品主键查询商品信息（支持 Redis 缓存与 F04 缓存击穿故障行为）。
     *
     * @param id 商品 ID
     * @return 商品详情及 {@code cacheHit} 标识
     */
    @GetMapping("/products/{id}")
    public Map<String, Object> getProduct(@PathVariable long id) {
        return orderService.getProduct(id);
    }

    /**
     * 检索订单列表（正常路径按地区与状态查询，F01 激活时退化为模糊全表慢查询）。
     *
     * @param region 区域过滤条件，默认 {@code cn-east}
     * @param status 订单状态过滤条件，默认 {@code PAID}
     * @param keyword 载荷关键字（仅在 F01 慢查询模式下用于 {@code LIKE} 扫描）
     * @return 包含 {@code count} 与 {@code items} 的订单结果集
     */
    @GetMapping("/orders/search")
    public Map<String, Object> searchOrders(
            @RequestParam(required = false) String region,
            @RequestParam(required = false) String status,
            @RequestParam(required = false) String keyword) {
        List<Map<String, Object>> items = orderService.searchOrders(region, status, keyword);
        return Map.of("count", items.size(), "items", items);
    }

    /**
     * 创建新订单并扣减对应商品库存。
     *
     * @param body 可选请求体，支持 {@code productId}、{@code quantity}、{@code orderRef} 字段
     * @return 已落库订单摘要信息
     */
    @PostMapping("/orders")
    public Map<String, Object> createOrder(@RequestBody(required = false) Map<String, Object> body) {
        long productId = 1L;
        int quantity = 1;
        String orderRef = "api";
        if (body != null) {
            if (body.get("productId") instanceof Number n) {
                productId = n.longValue();
            }
            if (body.get("quantity") instanceof Number n) {
                quantity = n.intValue();
            }
            if (body.get("orderRef") instanceof String s && !s.isBlank()) {
                orderRef = s;
            }
        }
        return orderService.createOrder(productId, quantity, orderRef);
    }

    /**
     * 处理下游依赖超时异常并返回 503 状态码。
     *
     * @param ex 下游超时异常
     * @return 503 错误响应体
     */
    @ExceptionHandler(DownstreamTimeoutException.class)
    public ResponseEntity<Map<String, Object>> handleDownstreamTimeout(DownstreamTimeoutException ex) {
        return errorResponse(HttpStatus.SERVICE_UNAVAILABLE, "DOWNSTREAM_TIMEOUT", ex.getMessage());
    }

    /**
     * 处理数据库访问或锁等待超时异常并返回 500 状态码。
     *
     * @param ex Spring 数据访问异常
     * @return 500 错误响应体
     */
    @ExceptionHandler(DataAccessException.class)
    public ResponseEntity<Map<String, Object>> handleDataAccess(DataAccessException ex) {
        log.error("Database access failure: {}", ex.getMessage());
        return errorResponse(HttpStatus.INTERNAL_SERVER_ERROR, "DATABASE_FAILURE", ex.getMostSpecificCause().getMessage());
    }

    /**
     * 处理非法订单参数异常并返回 400 状态码。
     *
     * @param ex 参数校验异常
     * @return 400 错误响应体
     */
    @ExceptionHandler(IllegalArgumentException.class)
    public ResponseEntity<Map<String, Object>> handleBadRequest(IllegalArgumentException ex) {
        return errorResponse(HttpStatus.BAD_REQUEST, "INVALID_ORDER_REQUEST", ex.getMessage());
    }

    /**
     * 兜底处理未预期异常并返回 500 状态码。
     *
     * @param ex 未捕获异常
     * @return 500 错误响应体
     */
    @ExceptionHandler(Exception.class)
    public ResponseEntity<Map<String, Object>> handleUnexpected(Exception ex) {
        log.error("Unhandled order error: {}", ex.getMessage(), ex);
        return errorResponse(HttpStatus.INTERNAL_SERVER_ERROR, "INTERNAL_ERROR", ex.getMessage());
    }

    /**
     * 组装包含错误码、错误详情与当前请求 {@code traceId} 的统一错误响应。
     *
     * @param status HTTP 状态码
     * @param code 业务错误码
     * @param message 错误描述信息
     * @return 标准化 JSON 错误响应实体
     */
    private ResponseEntity<Map<String, Object>> errorResponse(HttpStatus status, String code, String message) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("error", code);
        payload.put("message", message);
        payload.put("traceId", MDC.get(TraceIdFilter.MDC_KEY));
        return ResponseEntity.status(status).body(payload);
    }
}
