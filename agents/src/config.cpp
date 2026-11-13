#include "config.h"

#include <iostream>
#include <fstream>
#include <iterator>
#include <stdexcept>
#include <cctype>

// ── Internal helpers ──

static std::string get_env(const std::string& name) {
    const char* val = std::getenv(name.c_str());
    return val ? std::string(val) : "";
}

static int get_env_int(const std::string& name, int default_value) {
    std::string val = get_env(name);
    if (val.empty()) return default_value;
    try { return std::stoi(val); }
    catch (...) { return default_value; }
}

/**
 * Read a single-value secret file (e.g. a Docker secret).
 * Trailing '\n' characters are stripped to match the Redis start wrapper,
 * which loads the same file through `$(cat ...)`.
 * @return false if the file cannot be opened.
 */
static bool read_secret_file(const std::string& path, std::string& out) {
    std::ifstream in(path, std::ios::binary);
    if (!in) return false;
    out.assign(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
    while (!out.empty() && out.back() == '\n') out.pop_back();
    return true;
}

// ── split_csv ──

std::vector<std::string> split_csv(const std::string& csv) {
    std::vector<std::string> result;
    if (csv.empty()) return result;

    std::stringstream ss(csv);
    std::string token;
    while (std::getline(ss, token, ',')) {
        // Trim leading/trailing whitespace
        size_t start = token.find_first_not_of(" \t\r\n");
        size_t end   = token.find_last_not_of(" \t\r\n");
        if (start != std::string::npos) {
            result.push_back(token.substr(start, end - start + 1));
        }
    }
    return result;
}

// ── print_usage ──

void print_usage(const char* program_name) {
    std::cout <<
        "Usage: " << program_name << " [OPTIONS]\n"
        "\n"
        "Pulse Telemetry Agent v" PULSE_AGENT_VERSION "\n"
        "Ultra-lightweight C++ container monitoring agent.\n"
        "\n"
        "Options:\n"
        "  -p, --pipeline-id=<id>       Pipeline identifier (required)\n"
        "      --redis-host=<host>       Redis hostname [default: localhost]\n"
        "      --redis-port=<port>       Redis port [default: 6379]\n"
        "      --redis-password-file=<path>\n"
        "                               File containing the Redis AUTH password\n"
        "  -i, --poll-interval=<sec>    Polling interval in seconds 1-60 [default: 3]\n"
        "      --docker-socket=<path>   Docker Unix socket path\n"
        "                               [default: /var/run/docker.sock]\n"
        "      --docker-host=<url>      Docker API endpoint, tcp://host:port or\n"
        "                               unix:///path (overrides --docker-socket)\n"
        "      --exclude=<csv>          Comma-separated container names to exclude\n"
        "                               [default: pulse-agent,redis]\n"
        "      --log-level=<level>      debug | info | warn | error [default: info]\n"
        "      --log-format=<format>    json | text [default: json]\n"
        "  -v, --version                Print version and exit\n"
        "  -h, --help                   Print this help and exit\n"
        "\n"
        "Environment variables (overridden by CLI flags):\n"
        "  PIPELINE_ID, REDIS_HOST, REDIS_PORT, REDIS_PASSWORD, REDIS_PASSWORD_FILE,\n"
        "  POLL_INTERVAL_SEC, DOCKER_SOCKET, DOCKER_HOST, EXCLUDE_CONTAINERS,\n"
        "  LOG_LEVEL, LOG_FORMAT\n"
        "\n"
        "Examples:\n"
        "  " << program_name << " --pipeline-id=prod-payments --redis-host=redis\n"
        "  " << program_name << " -p staging -i 5 --log-format=text\n"
        "  PIPELINE_ID=dev " << program_name << "\n";
}

// ── AgentConfig::validate ──

std::string AgentConfig::validate() const {
    if (pipeline_id.empty())
        return "PIPELINE_ID is required. Set via --pipeline-id=<id> or PIPELINE_ID env var.";
    if (docker_socket.empty() && docker_host.empty())
        return "DOCKER_SOCKET cannot be empty.";
    if (!docker_host.empty() &&
        docker_host.rfind("tcp://", 0) != 0 && docker_host.rfind("unix://", 0) != 0)
        return "DOCKER_HOST must start with tcp:// or unix://. Got: " + docker_host;
    if (redis_host.empty())
        return "REDIS_HOST cannot be empty.";
    if (redis_port < 1 || redis_port > 65535)
        return "REDIS_PORT must be 1-65535. Got: " + std::to_string(redis_port);
    if (!secret_load_error.empty())
        return secret_load_error;
    if (redis_password == "__SET_ME__")
        return "Redis password is still the __SET_ME__ placeholder. "
               "Set REDIS_PASSWORD_FILE / REDIS_PASSWORD to the real value.";
    if (poll_interval_sec < 1 || poll_interval_sec > 60)
        return "POLL_INTERVAL_SEC must be 1-60. Got: " + std::to_string(poll_interval_sec);

    std::string ll = log_level;
    std::transform(ll.begin(), ll.end(), ll.begin(), ::tolower);
    if (ll != "debug" && ll != "info" && ll != "warn" && ll != "error")
        return "LOG_LEVEL must be debug|info|warn|error. Got: " + log_level;

    std::string lf = log_format;
    std::transform(lf.begin(), lf.end(), lf.begin(), ::tolower);
    if (lf != "json" && lf != "text")
        return "LOG_FORMAT must be json|text. Got: " + log_format;

    return "";  // valid
}

// ── AgentConfig::to_string ──

std::string AgentConfig::to_string() const {
    std::ostringstream oss;
    oss << "pipeline_id="     << pipeline_id
        << " docker="         << docker_endpoint()
        << " redis="          << redis_host << ":" << redis_port
        << " redis_auth="     << (redis_password.empty() ? "off" : "on")   // never the value
        << " poll_interval="  << poll_interval_sec << "s"
        << " log_level="      << log_level
        << " log_format="     << log_format
        << " agent_version="  << agent_version;
    oss << " exclude=[";
    for (size_t i = 0; i < exclude_containers.size(); ++i) {
        if (i) oss << ",";
        oss << exclude_containers[i];
    }
    oss << "]";
    return oss.str();
}

// ── parse_config ──

AgentConfig parse_config(int argc, char* argv[]) {
    AgentConfig config;

    // ── Step 1: Override with environment variables ──
    std::string env_pid = get_env("PIPELINE_ID");
    if (!env_pid.empty()) config.pipeline_id = env_pid;

    std::string env_rhost = get_env("REDIS_HOST");
    if (!env_rhost.empty()) config.redis_host = env_rhost;

    config.redis_port          = get_env_int("REDIS_PORT", config.redis_port);
    config.redis_password      = get_env("REDIS_PASSWORD");
    config.redis_password_file = get_env("REDIS_PASSWORD_FILE");
    config.poll_interval_sec   = get_env_int("POLL_INTERVAL_SEC", config.poll_interval_sec);

    std::string env_sock = get_env("DOCKER_SOCKET");
    if (!env_sock.empty()) config.docker_socket = env_sock;

    config.docker_host = get_env("DOCKER_HOST");

    std::string env_exclude = get_env("EXCLUDE_CONTAINERS");
    if (!env_exclude.empty()) config.exclude_containers = split_csv(env_exclude);

    std::string env_ll = get_env("LOG_LEVEL");
    if (!env_ll.empty()) config.log_level = env_ll;

    std::string env_lf = get_env("LOG_FORMAT");
    if (!env_lf.empty()) config.log_format = env_lf;

    // ── Step 2: Override with CLI arguments (highest precedence) ──
    for (int i = 1; i < argc; ++i) {
        std::string arg(argv[i]);

        // ── Help / Version ──
        if (arg == "--help" || arg == "-h") {
            print_usage(argv[0]);
            std::exit(0);
        }
        if (arg == "--version" || arg == "-v") {
            std::cout << "pulse-agent version " PULSE_AGENT_VERSION "\n";
            std::exit(0);
        }

        // ── --key=value format ──
        size_t eq = arg.find('=');
        if (eq != std::string::npos) {
            std::string key = arg.substr(0, eq);
            std::string val = arg.substr(eq + 1);

            if      (key == "--pipeline-id")    config.pipeline_id        = val;
            else if (key == "--redis-host")     config.redis_host         = val;
            else if (key == "--redis-port")     { try { config.redis_port = std::stoi(val); } catch (...) {} }
            else if (key == "--redis-password-file") config.redis_password_file = val;
            else if (key == "--poll-interval")  { try { config.poll_interval_sec = std::stoi(val); } catch (...) {} }
            else if (key == "--docker-socket")  config.docker_socket      = val;
            else if (key == "--docker-host")    config.docker_host        = val;
            else if (key == "--exclude")        config.exclude_containers = split_csv(val);
            else if (key == "--log-level")      config.log_level          = val;
            else if (key == "--log-format")     config.log_format         = val;
            continue;
        }

        // ── -p <value> and -i <value> short flags ──
        if ((arg == "-p" || arg == "--pipeline-id") && i + 1 < argc) {
            config.pipeline_id = argv[++i];
        } else if ((arg == "-i" || arg == "--poll-interval") && i + 1 < argc) {
            try { config.poll_interval_sec = std::stoi(argv[++i]); } catch (...) {}
        }
    }

    // ── Step 3: Resolve the Redis password file (overrides REDIS_PASSWORD) ──
    if (!config.redis_password_file.empty() &&
        !read_secret_file(config.redis_password_file, config.redis_password)) {
        config.secret_load_error =
            "Cannot read REDIS_PASSWORD_FILE: " + config.redis_password_file;
    }

    return config;
}
