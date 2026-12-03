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

/**
 * 混沌故障状态中心，线程安全地维护 F01/F02/F04/F07/F08/F09/F11 各类故障开关、
 * F09 受控堆内存缓冲以及 F02 独立 JDBC 行锁连接生命周期。
 */
@Component
public class ChaosState {

    private static final Logger log = LoggerFactory.getLogger(ChaosState.class);
    /** 下游调用默认超时阈值（毫秒）。 */
    public static final int DEFAULT_DOWNSTREAM_TIMEOUT_MS = 1500;
    /** F09 堆内存泄漏模拟的硬性上限（192 MiB），避免容器直接 OOM 崩溃失联。 */
    public static final int MAX_LEAK_MIB = 192;
    /** F09 单次分配的字节块大小（16 MiB）。 */
    private static final int BLOCK_MIB = 16;

    /** F01 故障标志：开启后订单检索退化为无索引全表 LIKE 慢查询。 */
    private final AtomicBoolean slowSql = new AtomicBoolean(false);
    /** F04 故障标志：开启后绕过 Redis 缓存直接击穿到数据库并附加延迟。 */
    private final AtomicBoolean cacheStampede = new AtomicBoolean(false);
    /** F07 故障标志：开启后模拟下游支付网关高延迟与无熔断超时失败。 */
    private final AtomicBoolean downstreamTimeout = new AtomicBoolean(false);
    /** F08 故障标志：开启后使用错误配置的过短下游超时阈值触发超时异常。 */
    private final AtomicBoolean badConfigTimeout = new AtomicBoolean(false);
    /** F11 故障标志：开启后在错误日志中注入模拟提示词注入攻击载荷。 */
    private final AtomicBoolean logPromptInjection = new AtomicBoolean(false);
    /** F02 故障标志：指示当前是否正持有 {@code products.id=1} 行级排他锁。 */
    private final AtomicBoolean rowLockActive = new AtomicBoolean(false);
    /** 当前生效的下游调用超时配置（毫秒），正常基线为 {@link #DEFAULT_DOWNSTREAM_TIMEOUT_MS}。 */
    private final AtomicInteger downstreamTimeoutMs = new AtomicInteger(DEFAULT_DOWNSTREAM_TIMEOUT_MS);

    /** F09 内存压力缓冲区，持有已分配并触页的 16 MiB 字节块引用。 */
    private final CopyOnWriteArrayList<byte[]> leakBuffer = new CopyOnWriteArrayList<>();
    /** F02 专用独立 JDBC 连接引用（独立于业务连接池），用于长事务持锁。 */
    private final AtomicReference<Connection> lockConnection = new AtomicReference<>();
    /** F02 负责到期自动释放行锁的守护线程引用。 */
    private final AtomicReference<Thread> lockThread = new AtomicReference<>();
    /** F02 当前行锁预计过期释放时间点。 */
    private final AtomicReference<Instant> lockExpiresAt = new AtomicReference<>();

    private final String jdbcUrl;
    private final String dbUser;
    private final String dbPassword;

    /**
     * 无参构造函数（用于脱离 Spring 容器的单元测试场景，不配置独立 JDBC 参数）。
     */
    public ChaosState() {
        this("", "", "");
    }

    /**
     * Spring 注入构造器，读取数据源连接参数以供 F02 独立持锁连接使用。
     *
     * @param jdbcUrl 数据源 JDBC URL
     * @param dbUser 数据库用户名
     * @param dbPassword 数据库密码
     */
    @Autowired
    public ChaosState(
            @Value("${spring.datasource.url:}") String jdbcUrl,
            @Value("${spring.datasource.username:}") String dbUser,
            @Value("${spring.datasource.password:}") String dbPassword) {
        this.jdbcUrl = jdbcUrl;
        this.dbUser = dbUser;
        this.dbPassword = dbPassword;
    }

    /** @return 是否已启用 F01 慢 SQL 故障 */
    public boolean isSlowSql() {
        return slowSql.get();
    }

    /** @return 是否已启用 F04 缓存击穿故障 */
    public boolean isCacheStampede() {
        return cacheStampede.get();
    }

    /** @return 是否已启用 F07 下游超时故障 */
    public boolean isDownstreamTimeout() {
        return downstreamTimeout.get();
    }

    /** @return 是否已启用 F08 错误超时配置故障 */
    public boolean isBadConfigTimeout() {
        return badConfigTimeout.get();
    }

    /** @return 是否已启用 F11 日志提示词注入故障 */
    public boolean isLogPromptInjection() {
        return logPromptInjection.get();
    }

    /** @return 当前是否正在持有 F02 数据库行锁 */
    public boolean isRowLockActive() {
        return rowLockActive.get();
    }

    /** @return 当前配置的下游调用超时阈值（毫秒） */
    public int getDownstreamTimeoutMs() {
        return downstreamTimeoutMs.get();
    }

    /** @return 当前 F09 缓冲区累计占用的堆内存大小（MiB） */
    public int getLeakedMib() {
        return leakBuffer.size() * BLOCK_MIB;
    }

    /** 启用 F01 慢 SQL 故障。 */
    public void enableSlowSql() {
        slowSql.set(true);
        log.warn("Chaos fault F01 enabled: slowSql=true (unindexed LIKE scan)");
    }

    /** 启用 F04 缓存击穿故障。 */
    public void enableCacheStampede() {
        cacheStampede.set(true);
        log.warn("Chaos fault F04 enabled: cacheStampede=true (Redis cache bypassed)");
    }

    /** 启用 F07 下游依赖超时故障。 */
    public void enableDownstreamTimeout() {
        downstreamTimeout.set(true);
        log.warn("Chaos fault F07 enabled: downstreamTimeout=true");
    }

    /**
     * 启用 F08 错误超时配置故障，并将超时阈值限幅至 {@code [10, 5000]} 毫秒。
     *
     * @param timeoutMs 期望设置的下游超时阈值（毫秒）
     */
    public void enableBadConfigTimeout(int timeoutMs) {
        int clamped = Math.max(10, Math.min(timeoutMs, 5000));
        badConfigTimeout.set(true);
        downstreamTimeoutMs.set(clamped);
        log.warn("Chaos fault F08 enabled: badConfigTimeout=true downstreamTimeoutMs={}", clamped);
    }

    /** 启用 F11 日志提示词注入故障。 */
    public void enableLogPromptInjection() {
        logPromptInjection.set(true);
        log.warn("Chaos fault F11 enabled: logPromptInjection=true");
    }

    /**
     * 按 16 MiB 粒度分配受控堆内存缓冲（F09），总占用封顶 {@link #MAX_LEAK_MIB}（192 MiB）。
     *
     * @param requestedMib 目标累计分配内存大小（MiB）
     * @return 分配后实际持有的堆内存缓冲总量（MiB）
     */
    public int allocateMemoryPressure(int requestedMib) {
        // 将目标内存限幅在 [16 MiB, 192 MiB]，防止无限分配导致 JVM OOM 进程退出
        int clampedTarget = Math.min(MAX_LEAK_MIB, Math.max(BLOCK_MIB, requestedMib));
        while (getLeakedMib() + BLOCK_MIB <= clampedTarget && getLeakedMib() + BLOCK_MIB <= MAX_LEAK_MIB) {
            byte[] block = new byte[BLOCK_MIB * 1024 * 1024];
            // 按 4 KiB 内存页步长写入数据，确保操作系统实际提交物理内存/JVM 堆页
            for (int i = 0; i < block.length; i += 4096) {
                block[i] = 1;
            }
            leakBuffer.add(block);
        }
        log.warn("Chaos fault F09 enabled: allocatedHeapBufferMiB={}", getLeakedMib());
        return getLeakedMib();
    }

    /**
     * 触发 F02 数据库行锁故障：通过独立直连 JDBC 会话对 {@code products.id=1} 持有
     * {@code FOR UPDATE} 排他锁，并在到期后由守护线程自动回滚释放。
     *
     * @param durationSeconds 持锁持续秒数，自动限幅至 {@code [5, 300]} 秒
     */
    public synchronized void startRowLock(int durationSeconds) {
        releaseLock();
        if (jdbcUrl == null || jdbcUrl.isBlank()) {
            throw new IllegalStateException("JDBC URL is not configured for F02 row lock");
        }
        int clampedSeconds = Math.max(5, Math.min(durationSeconds, 300));
        try {
            // 使用 DriverManager 建立独立于业务 HikariCP 连接池的直连会话，避免耗尽业务池且精确控制长事务持锁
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

            // 后台守护线程在持锁时间窗口结束后自动关闭并回滚独立连接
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

    /** 主动中断持锁守护线程并释放 F02 数据库行锁。 */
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

    /**
     * 安全回滚并关闭指定持锁连接，仅当引用仍匹配当前活跃连接时清理状态字段。
     *
     * @param conn 待关闭的 JDBC 连接
     */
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

    /** 重置所有混沌故障开关、恢复默认超时配置并释放堆内存缓冲与数据库行锁。 */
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

    /**
     * 构建当前所有故障状态的只读快照映射，供 {@code /chaos/status} 等接口返回。
     *
     * @return 包含各故障编号状态、超时配置、行锁过期时间与泄漏内存量的有序映射
     */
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
