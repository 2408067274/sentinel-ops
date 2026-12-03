package com.sentinelops.target;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.MDC;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.util.UUID;

/**
 * 请求链路追踪 Servlet 过滤器，每次请求仅执行一次：提取或生成 16 位 {@code X-Trace-Id}，
 * 写入 SLF4J MDC 并在响应头回传，以串联结构化日志与错误响应。
 */
@Component
public class TraceIdFilter extends OncePerRequestFilter {

    /** 链路追踪 HTTP 请求/响应头名称。 */
    public static final String HEADER_NAME = "X-Trace-Id";
    /** 写入 SLF4J MDC 的键名，需与 {@link JsonLogLayout} 读取键保持一致。 */
    public static final String MDC_KEY = "traceId";

    /**
     * 提取或生成本次请求的 {@code traceId}，并在请求结束后清理 MDC 上下文。
     *
     * @param request HTTP 请求对象
     * @param response HTTP 响应对象
     * @param filterChain Servlet 过滤器链
     * @throws ServletException Servlet 处理异常
     * @throws IOException I/O 异常
     */
    @Override
    protected void doFilterInternal(HttpServletRequest request,
                                    HttpServletResponse response,
                                    FilterChain filterChain) throws ServletException, IOException {
        String traceId = request.getHeader(HEADER_NAME);
        if (traceId == null || traceId.isBlank()) {
            traceId = UUID.randomUUID().toString().replace("-", "").substring(0, 16);
        }
        MDC.put(MDC_KEY, traceId);
        response.setHeader(HEADER_NAME, traceId);
        try {
            filterChain.doFilter(request, response);
        } finally {
            // 必须在 finally 中移除 MDC 键，防止 Servlet 线程池复用线程时污染后续请求日志
            MDC.remove(MDC_KEY);
        }
    }
}
