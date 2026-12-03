package com.sentinelops.target;

import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.classic.spi.ThrowableProxyUtil;
import ch.qos.logback.core.LayoutBase;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;

import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * 自定义 Logback 单行 JSON 日志布局器，输出时间戳、级别、记录器、线程名、MDC {@code traceId}
 * 及包含异常堆栈的消息正文，供 Promtail/Loki 等日志管道结构化采集。
 */
public class JsonLogLayout extends LayoutBase<ILoggingEvent> {

    /** 线程安全的 Jackson 序列化器实例。 */
    private static final ObjectMapper MAPPER = new ObjectMapper();

    /**
     * 将单条 Logback 日志事件格式化为带换行符的 JSON 行。
     *
     * @param event Logback 日志事件
     * @return 单行 JSON 字符串
     */
    @Override
    public String doLayout(ILoggingEvent event) {
        Map<String, Object> record = new LinkedHashMap<>();
        record.put("ts", Instant.ofEpochMilli(event.getTimeStamp()).toString());
        record.put("level", event.getLevel().toString());
        record.put("logger", event.getLoggerName());
        record.put("thread", event.getThreadName());
        String traceId = event.getMDCPropertyMap().get("traceId");
        record.put("traceId", traceId != null ? traceId : "");
        String msg = event.getFormattedMessage();
        if (event.getThrowableProxy() != null) {
            msg = msg + " | " + ThrowableProxyUtil.asString(event.getThrowableProxy());
        }
        record.put("msg", msg);
        try {
            return MAPPER.writeValueAsString(record) + System.lineSeparator();
        } catch (JsonProcessingException e) {
            // 序列化异常时回退为固定结构 JSON，避免日志组件抛出异常影响业务输出
            return "{\"ts\":\"" + Instant.now() + "\",\"level\":\"ERROR\",\"msg\":\"json-log-serialization-error\"}"
                    + System.lineSeparator();
        }
    }
}
