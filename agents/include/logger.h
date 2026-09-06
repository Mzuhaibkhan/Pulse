#pragma once

#include <string>
#include <iostream>
#include <chrono>
#include <ctime>
#include <cstdio>
#include <nlohmann/json.hpp>

// ═══════════════════════════════════════════════════════════════════
// Log Levels & Format
// ═══════════════════════════════════════════════════════════════════

enum class LogLevel {
    DEBUG = 0,      ///< Verbose development-time output
    INFO  = 1,      ///< Normal operational messages
    WARN  = 2,      ///< Recoverable issues (buffering, retries)
    ERROR = 3       ///< Critical failures (cannot connect, parse errors)
};

enum class LogFormat {
    JSON,           ///< Structured JSON — for production / log aggregation
    TEXT            ///< Human-readable — for development
};

// ═══════════════════════════════════════════════════════════════════
// Logger — Singleton structured logging utility
// ═══════════════════════════════════════════════════════════════════

/**
 * Singleton logger that outputs structured log lines to stderr.
 *
 * JSON format example:
 *   {"timestamp":"2026-08-15T01:15:03.412Z","level":"INFO",
 *    "component":"pulse-agent","pipeline_id":"prod-payments",
 *    "message":"Scraped 3 containers","context":{"count":3}}
 *
 * TEXT format example:
 *   [2026-08-15T01:15:03.412Z] [INFO] [pulse-agent] Scraped 3 containers count=3
 *
 * Usage:
 *   Logger::instance().configure(LogLevel::INFO, LogFormat::JSON, "prod-payments");
 *   Logger::instance().info("Started", {{"version", "1.0.0"}});
 *   Logger::instance().warn("Buffer growing", {{"size", 42}});
 */
class Logger {
public:
    /** Get the singleton instance (Meyer's singleton — thread-safe in C++11+). */
    static Logger& instance();

    /**
     * Configure the logger. Call before any log output.
     *
     * @param level       Minimum log level to output
     * @param format      Output format (JSON or TEXT)
     * @param pipeline_id Pipeline ID embedded in every log line
     */
    void configure(LogLevel level, LogFormat format, const std::string& pipeline_id);

    /**
     * Log a message with optional structured context.
     *
     * @param level   Log level for this message
     * @param message Human-readable message string
     * @param context Optional JSON object with structured key-value pairs
     */
    void log(LogLevel level, const std::string& message,
             const nlohmann::json& context = {});

    // ── Convenience methods ──
    void debug(const std::string& msg, const nlohmann::json& ctx = {});
    void info (const std::string& msg, const nlohmann::json& ctx = {});
    void warn (const std::string& msg, const nlohmann::json& ctx = {});
    void error(const std::string& msg, const nlohmann::json& ctx = {});

private:
    Logger() = default;
    ~Logger() = default;
    Logger(const Logger&) = delete;
    Logger& operator=(const Logger&) = delete;

    LogLevel    level_       = LogLevel::INFO;
    LogFormat   format_      = LogFormat::JSON;
    std::string pipeline_id_ = "unconfigured";

    std::string level_to_string(LogLevel level) const;
    std::string generate_timestamp() const;
};
