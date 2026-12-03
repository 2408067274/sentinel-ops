package com.sentinelops.target;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * 靶场订单服务 Spring Boot 启动入口。
 */
@SpringBootApplication
public class OrderServiceApplication {

    /**
     * 启动目标微服务应用上下文。
     *
     * @param args 命令行启动参数
     */
    public static void main(String[] args) {
        SpringApplication.run(OrderServiceApplication.class, args);
    }
}
