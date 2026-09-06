#include "logger.h"
#include <sstream>
#include <iomanip>
#include <algorithm>  // std::transform
#include <chrono>
#include <ctime>
#include <cstdio>

// ── Singleton ──

Logger& Logger::instance() {
    static Logger logger;
    return logger;
}

// ── configure ──

void Logger::configure(LogLevel level, LogFormat format, const std::string& pipeline_id) {
    level_       = level;
    format_      = format;
    pipeline_id_ = pipeline_id;
}

// ── log ──

void Logger::log(LogLevel level, const std::string& message,
                 const nlohmann::json& context)
{
    // Filter by configured minimum level
    if (static_cast<int>(level) < static_cast<int>(level_)) return;

    std::string ts  = generate_timestamp();
    std::string lvl = level_to_string(level);

    if (format_ == LogFormat::JSON) {
        nlohmann::json entry;
        entry["timestamp"]   = ts;
        entry["level"]       = lvl;
        entry["component"]   = "pulse-agent";
        entry["pipeline_id"] = pipeline_id_;
        entry["message"]     = message;

        if (!context.empty()) {
            entry["context"] = context;
        }

        std::cerr << entry.dump() << "\n";

    } else {
        // TEXT format: [timestamp] [LEVEL] [pulse-agent] message key=value ...
        std::ostringstream oss;
        oss << "[" << ts << "] [" << lvl << "] [pulse-agent] " << message;

        if (!context.empty() && context.is_object()) {
            for (auto& [key, value] : context.items()) {
                oss << " " << key << "=" << value.dump();
            }
        }

        std::cerr << oss.str() << "\n";
    }
}

// ── Convenience methods ──

void Logger::debug(const std::string& msg, const nlohmann::json& ctx) { log(LogLevel::DEBUG, msg, ctx); }
void Logger::info (const std::string& msg, const nlohmann::json& ctx) { log(LogLevel::INFO,  msg, ctx); }
void Logger::warn (const std::string& msg, const nlohmann::json& ctx) { log(LogLevel::WARN,  msg, ctx); }
void Logger::error(const std::string& msg, const nlohmann::json& ctx) { log(LogLevel::ERROR, msg, ctx); }

// ── level_to_string ──

std::string Logger::level_to_string(LogLevel level) const {
    switch (level) {
        case LogLevel::DEBUG: return "DEBUG";
        case LogLevel::INFO:  return "INFO";
        case LogLevel::WARN:  return "WARN";
        case LogLevel::ERROR: return "ERROR";
        default:              return "UNKNOWN";
    }
}

// ── generate_timestamp ──

std::string Logger::generate_timestamp() const {
    using namespace std::chrono;

    auto now        = system_clock::now();
    auto time_t_now = system_clock::to_time_t(now);
    auto ms         = duration_cast<milliseconds>(now.time_since_epoch()) % 1000;

    char date_buf[32];
    std::strftime(date_buf, sizeof(date_buf), "%Y-%m-%dT%H:%M:%S", std::gmtime(&time_t_now));

    char result[40];
    std::snprintf(result, sizeof(result), "%s.%03dZ", date_buf, static_cast<int>(ms.count()));

    return std::string(result);
}
