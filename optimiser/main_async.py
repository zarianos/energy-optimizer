#!/usr/bin/env python3
print("Starting Energy Optimizer...")

try:
    import asyncio
    import os
    import time
    from prometheus_client import start_http_server, Gauge
    print("All imports successful")
except Exception as e:
    print(f"Import error: {e}")
    import sys
    sys.exit(1)

# Simple metrics
power_gauge = Gauge('optimizer_power_watts', 'Current power consumption')
action_gauge = Gauge('optimizer_last_action', 'Last action taken')

async def main():
    print("⚡ Energy Optimizer Starting (Minimal Version)...")
    
    # Start metrics server
    start_http_server(9105)
    print("📊 Metrics server started on port 9105")
    
    cycle = 0
    while True:
        cycle += 1
        print(f"Cycle {cycle}: Running optimization...")
        
        # Simulate some metrics
        power_gauge.set(100 + (cycle % 10))
        action_gauge.set(cycle % 4)
        
        await asyncio.sleep(30)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:
        print(f"Error in main: {e}")
        import traceback
        traceback.print_exc()
