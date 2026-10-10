import json
import time
import random

start_time = 1728462890

raw_data = []
feature_data = []

cpu_base = 10.0
mem_base = 500 * 1024 * 1024
mem_limit = 2 * 1024 * 1024 * 1024

for i in range(50):
    current_time = start_time + (i * 5) # metrics scraped every 5 seconds
    
    # Simulate a sudden load spike between the 20th and 30th sample
    if 20 <= i <= 30:
        cpu_val = random.uniform(80.0, 95.0)
        mem_val = mem_base + (i - 20) * 10 * 1024 * 1024
    else:
        cpu_val = random.uniform(5.0, 15.0)
        mem_val = mem_base + random.uniform(-5, 5) * 1024 * 1024
        
    rx_bytes = random.randint(1000, 50000)
    tx_bytes = random.randint(500, 20000)
    
    # 1. Raw Telemetry Output
    raw = {
        "pipeline_id": "pipeline-prod-payment",
        "container_id": "8f3a9c2b4e1d",
        "timestamp": current_time,
        "metrics": {
            "cpu_usage_percent": round(cpu_val, 2),
            "memory_usage_bytes": int(mem_val),
            "memory_limit_bytes": mem_limit,
            "network_rx_bytes": rx_bytes,
            "network_tx_bytes": tx_bytes
        }
    }
    raw_data.append(raw)
    
    # 2. Engineered Features Calculation (simulating the Pandas logic)
    # 1 minute = 12 samples (at 5 sec intervals)
    cpu_rolling_1m = round(sum([r["metrics"]["cpu_usage_percent"] for r in raw_data[-12:]]) / len(raw_data[-12:]), 2)
    
    mem_delta = int(mem_val - raw_data[max(0, len(raw_data)-13)]["metrics"]["memory_usage_bytes"])
    
    feat = {
        "pipeline_id": "pipeline-prod-payment",
        "container_id": "8f3a9c2b4e1d",
        "timestamp": current_time,
        "features": {
            "cpu_rolling_avg_1m": cpu_rolling_1m,
            "memory_usage_percent": round(mem_val / mem_limit * 100, 2),
            "memory_delta_1m_bytes": mem_delta,
            "network_rx_rate_bps": rx_bytes // 5,
            "network_tx_rate_bps": tx_bytes // 5
        }
    }
    feature_data.append(feat)

output_data = {
    "metadata": {
        "description": "50 sequential telemetry events simulating a container undergoing a load spike",
        "interval_seconds": 5,
        "total_duration_seconds": 50 * 5
    },
    "raw_telemetry_stream": raw_data,
    "engineered_feature_stream": feature_data
}

with open("c:/Github/Pulse/Pulse/tests/sample_telemetry_50.json", "w") as f:
    json.dump(output_data, f, indent=2)

print("Successfully generated 50 sample data points.")
