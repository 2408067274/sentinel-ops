package com.sentinelops.target;

/**
 * 下游依赖调用超时异常（由 F07 或 F08 故障路径触发），在控制器层统一映射为 HTTP 503。
 */
public class DownstreamTimeoutException extends RuntimeException {

    /**
     * 使用指定超时详情消息构造异常。
     *
     * @param message 超时上下文描述信息
     */
    public DownstreamTimeoutException(String message) {
        super(message);
    }
}
