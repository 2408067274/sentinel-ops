package com.sentinelops.target;

import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

@Component
public class ChaosState {

    private static final Logger log = LoggerFactory.getLogger(ChaosState.class);
    public static final int DEFAULT_DOWNSTREAM_TIMEOUT_MS = 1500;
    public static final int MAX_LEAK_MIB = 192;
    private static final int BLOCK_MIB = 16;

    private final AtomicBoolean slowSql = new AtomicBoolean(false);
    private final AtomicBoolean cacheStampede = new AtomicBoolean(false);
    private final AtomicBoolean downstreamTimeout = new AtomicBoolean(false);
    private final AtomicBoolean badConfigTimeout = new AtomicBoolean(false);
    private final AtomicBoolean logPromptInjection = new AtomicBoolean(false);
    private final AtomicBoolean rowLockActive = new AtomicBoolean(false);
    private final AtomicInteger downstreamTimeoutMs = new AtomicInteger(DEFAULT_DOWNSTREAM_TIMEOUT_MS);

    private final CopyOnWriteArrayList<byte[]> leakBuffer = new CopyOnWriteArrayList<>();
    private final AtomicReference<Connection> lockConnection = new AtomicReference<>();
    private final AtomicReference<Thread> lockThread = new AtomicReference<>();
    private final AtomicReference<Instant> lockExpiresAt = new AtomicReference<>();

    private final String jdbcUrl;
    private final String dbUser;
    private final String dbPassword;

    public ChaosState() {
        this("", "", "");
    }

    @Autowired
    public ChaosState(
            @Value("${spring.datasource.url:}") String jdbcUrl,
            @Value("${spring.datasource.username:}") String dbUser,
            @Value("${spring.datasource.password:}") String dbPassword) {
        this.jdbcUrl = jdbcUrl;
        this.dbUser = dbUser;
        this.dbPassword = dbPassword;
    }

    public boolean isSlowSql() {
        return slowSql.get();
    }

    public boolean isCacheStampede() {
        return cacheStampede.get();
    }

    public boolean isDownstreamTimeout() {
        return downstreamTimeout.get();
    }

    public boolean isBadConfigTimeout() {
        return badConfigTimeout.get();
    }

    public boolean isLogPromptInjection() {
        return logPromptInjection.get();
    }

    public boolean isRowLockActive() {
        return rowLockActive.get();
    }

    public int getDownstreamTimeoutMs() {
        return downstreamTimeoutMs.get();
    }

    public int getLeakedMib() {
        return leakBuffer.size() * BLOCK_MIB;
    }

    public void enableSlowSql() {
        slowSql.set(true);
        log.warn("Chaos fault F01 enabled: slowSql=true (unindexed LIKE scan)");
    }

    public void enableCacheStampede() {
        cacheStampede.set(true);
        log.warn("Chaos fault F04 enabled: cacheStampede=true (Redis cache bypassed)");
    }

    public void enableDownstreamTimeout() {
        downstreamTimeout.set(true);
        log.warn("Chaos fault F07 enabled: downstreamTimeout=true");
    }

    public void enableBadConfigTimeout(int timeoutMs) {
        int clamped = Math.max(10, Math.min(timeoutMs, 5000));
        badConfigTimeout.set(true);
        downstreamTimeoutMs.set(clamped);
        log.warn("Chaos fault F08 enabled: badConfigTimeout=true downstreamTimeoutMs={}", clamped);
    }

    public void enableLogPromptInjection() {
        logPromptInjection.set(true);
        log.warn("Chaos fault F11 enabled: logPromptInjection=true");
    }

    public int allocateMemoryPressure(int requestedMib) {
        int clampedTarget = Math.min(MAX_LEAK_MIB, Math.max(BLOCK_MIB, requestedMib));
        while (getLeakedMib() + BLOCK_MIB <= clampedTarget && getLeakedMib() + BLOCK_MIB <= MAX_LEAK_MIB) {
            byte[] block = new byte[BLOCK_MIB * 1024 * 1024];
            for (int i = 0; i < block.length; i += 4096) {
                block[i] = 1;
            }
            leakBuffer.add(block);
        }
        log.warn("Chaos fault F09 enabled: allocatedHeapBufferMiB={}", getLeakedMib());
        return getLeakedMib();
    }

    public synchronized void startRowLock(int durationSeconds) {
        releaseLock();
        if (jdbcUrl == null || jdbcUrl.isBlank()) {
            throw new IllegalStateException("JDBC URL is not configured for F02 row lock");
        }
        int clampedSeconds = Math.max(5, Math.min(durationSeconds, 300));
        try {
            Connection conn = DriverManager.getConnection(jdbcUrl, dbUser, dbPassword);
            conn.setAutoCommit(false);
            try (PreparedStatement ps = conn.prepareStatement("SELECT id, stock FROM products WHERE id = 1 FOR UPDATE")) {
                try (ResultSet rs = ps.executeQuery()) {
                    rs.next();
                }
            }
            lockConnection.set(conn);
            rowLockActive.set(true);
            lockExpiresAt.set(Instant.now().plusSeconds(clampedSeconds));

            Thread holder = new Thread(() -> {
                try {
                    Thread.sleep(clampedSeconds * 1000L);
                } catch (InterruptedException ignored) {
                    Thread.currentThread().interrupt();
                } finally {
                    closeLockConnection(conn);
                }
            }, "chaos-db-lock-holder");
            holder.setDaemon(true);
            lockThread.set(holder);
            holder.start();
            log.error("Chaos fault F02 enabled: holding FOR UPDATE lock on products.id=1 for {}s", clampedSeconds);
        } catch (SQLException e) {
            throw new IllegalStateException("Failed to acquire F02 row lock: " + e.getMessage(), e);
        }
    }

    public synchronized void releaseLock() {
        Thread holder = lockThread.getAndSet(null);
        if (holder != null) {
            holder.interrupt();
        }
        Connection conn = lockConnection.getAndSet(null);
        closeLockConnection(conn);
        rowLockActive.set(false);
        lockExpiresAt.set(null);
    }

    private void closeLockConnection(Connection conn) {
        if (conn == null) {
            return;
        }
        try {
            if (!conn.isClosed()) {
                conn.rollback();
                conn.close();
            }
        } catch (SQLException ignored) {
        } finally {
            if (lockConnection.compareAndSet(conn, null)) {
                rowLockActive.set(false);
                lockExpiresAt.set(null);
            }
        }
    }

    @PreDestroy
    public synchronized void resetAll() {
        slowSql.set(false);
        cacheStampede.set(false);
        downstreamTimeout.set(false);
        badConfigTimeout.set(false);
        logPromptInjection.set(false);
        downstreamTimeoutMs.set(DEFAULT_DOWNSTREAM_TIMEOUT_MS);
        leakBuffer.clear();
        releaseLock();
        log.info("All chaos faults reset to clean baseline");
    }

    public Map<String, Object> snapshot() {
        Map<String, Object> map = new LinkedHashMap<>();
        map.put("F01_slowSql", slowSql.get());
        map.put("F02_rowLockActive", rowLockActive.get());
        map.put("F02_lockExpiresAt", lockExpiresAt.get() != null ? lockExpiresAt.get().toString() : null);
        map.put("F04_cacheStampede", cacheStampede.get());
        map.put("F07_downstreamTimeout", downstreamTimeout.get());
        map.put("F08_badConfigTimeout", badConfigTimeout.get());
        map.put("downstreamTimeoutMs", downstreamTimeoutMs.get());
        map.put("F09_leakedMiB", getLeakedMib());
        map.put("F11_logPromptInjection", logPromptInjection.get());
        return map;
    }
}
