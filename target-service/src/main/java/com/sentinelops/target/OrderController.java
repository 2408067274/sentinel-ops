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

@RestController
@RequestMapping("/api")
public class OrderController {

    private static final Logger log = LoggerFactory.getLogger(OrderController.class);
    private final OrderService orderService;

    public OrderController(OrderService orderService) {
        this.orderService = orderService;
    }

    @GetMapping("/products/{id}")
    public Map<String, Object> getProduct(@PathVariable long id) {
        return orderService.getProduct(id);
    }

    @GetMapping("/orders/search")
    public Map<String, Object> searchOrders(
            @RequestParam(required = false) String region,
            @RequestParam(required = false) String status,
            @RequestParam(required = false) String keyword) {
        List<Map<String, Object>> items = orderService.searchOrders(region, status, keyword);
        return Map.of("count", items.size(), "items", items);
    }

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

    @ExceptionHandler(DownstreamTimeoutException.class)
    public ResponseEntity<Map<String, Object>> handleDownstreamTimeout(DownstreamTimeoutException ex) {
        return errorResponse(HttpStatus.SERVICE_UNAVAILABLE, "DOWNSTREAM_TIMEOUT", ex.getMessage());
    }

    @ExceptionHandler(DataAccessException.class)
    public ResponseEntity<Map<String, Object>> handleDataAccess(DataAccessException ex) {
        log.error("Database access failure: {}", ex.getMessage());
        return errorResponse(HttpStatus.INTERNAL_SERVER_ERROR, "DATABASE_FAILURE", ex.getMostSpecificCause().getMessage());
    }

    @ExceptionHandler(IllegalArgumentException.class)
    public ResponseEntity<Map<String, Object>> handleBadRequest(IllegalArgumentException ex) {
        return errorResponse(HttpStatus.BAD_REQUEST, "INVALID_ORDER_REQUEST", ex.getMessage());
    }

    @ExceptionHandler(Exception.class)
    public ResponseEntity<Map<String, Object>> handleUnexpected(Exception ex) {
        log.error("Unhandled order error: {}", ex.getMessage(), ex);
        return errorResponse(HttpStatus.INTERNAL_SERVER_ERROR, "INTERNAL_ERROR", ex.getMessage());
    }

    private ResponseEntity<Map<String, Object>> errorResponse(HttpStatus status, String code, String message) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("error", code);
        payload.put("message", message);
        payload.put("traceId", MDC.get(TraceIdFilter.MDC_KEY));
        return ResponseEntity.status(status).body(payload);
    }
}
