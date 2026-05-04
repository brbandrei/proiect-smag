#!/usr/bin/env python3

import sys
import os
import asyncio

# Setup paths
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from global_vars import TESTS_DIR
from agents.EnvironmentAgent import EnvironmentAgent, parse_input_file


async def main():
    if len(sys.argv) > 1:
        config_file = sys.argv[1]
    else:
        config_file = os.path.join(TESTS_DIR, "system__FV_sys8.txt")

    if not os.path.exists(config_file):
        print(f"Error: Configuration file not found: {config_file}")
        sys.exit(1)

    config = parse_input_file(config_file)
    env_agent = EnvironmentAgent("environment@localhost", "password", config)

    print("[ENV] Starting environment agent...")
    await env_agent.start()
    print("[ENV] Running. Press Ctrl+C to stop.")

    try:
        while True:
            await asyncio.sleep(1)
    except KeyboardInterrupt:
        print("\n[ENV] Stopping...")
    finally:
        await env_agent.stop()


if __name__ == "__main__":
    asyncio.run(main())
