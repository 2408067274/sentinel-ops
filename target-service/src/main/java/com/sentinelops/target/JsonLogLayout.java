package com.sentinelops.target;

import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.classic.spi.ThrowableProxyUtil;
import ch.qos.logback.core.LayoutBase;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;

import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;

public class JsonLogLayout extends LayoutBase<ILoggingEvent> {

    private static final ObjectMapper MAPPER = new ObjectMapper();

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
            return "{\"ts\":\"" + Instant.now() + "\",\"level\":\"ERROR\",\"msg\":\"json-log-serialization-error\"}"
                    + System.lineSeparator();
        }
    }
}
