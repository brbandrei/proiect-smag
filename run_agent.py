#!/usr/bin/env python3

import sys
import os
import asyncio

# Setup paths
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agents.CognitiveAgent import CognitiveAgent


HELP_TEXT = """
Commands:
    state | get_state
    move <north|south|east|west>
    pick <color>
    drop
    use <north|south|east|west>
    transfer <points> <target_color>
    tell <target_color|jid> <message>
    help
    quit | exit
""".strip()


def parse_command(line):
    parts = line.strip().split()
    if not parts:
        return None, None

    cmd = parts[0].lower()

    if cmd in {"state", "get_state"}:
        return {"action": "GET_STATE", "label": "Get state"}, None

    if cmd == "move":
        if len(parts) != 2:
            return None, "Usage: move <north|south|east|west>"
        direction = parts[1].upper()
        if direction not in {"NORTH", "SOUTH", "EAST", "WEST"}:
            return None, "Invalid direction"
        return {
            "action": "APPLY",
            "label": f"Move {direction.lower()}",
            "operation": {"type": "MOVE", "direction": direction}
        }, None

    if cmd == "pick":
        if len(parts) != 2:
            return None, "Usage: pick <color>"
        color = parts[1].lower()
        return {
            "action": "APPLY",
            "label": f"Pick {color} tile",
            "operation": {"type": "PICK", "tile_color": color}
        }, None

    if cmd == "drop":
        return {
            "action": "APPLY",
            "label": "Drop tile",
            "operation": {"type": "DROP"}
        }, None

    if cmd == "use":
        if len(parts) != 2:
            return None, "Usage: use <north|south|east|west>"
        direction = parts[1].upper()
        if direction not in {"NORTH", "SOUTH", "EAST", "WEST"}:
            return None, "Invalid direction"
        return {
            "action": "APPLY",
            "label": f"Use tile {direction.lower()}",
            "operation": {"type": "USE_TILE", "direction": direction}
        }, None

    if cmd == "transfer":
        if len(parts) != 3:
            return None, "Usage: transfer <points> <target_color>"
        try:
            points = int(parts[1])
        except ValueError:
            return None, "Points must be an integer"
        target = parts[2].lower()
        return {
            "action": "APPLY",
            "label": f"Transfer {points} to {target}",
            "operation": {"type": "TRANSFER_POINTS", "points": points, "target_agent": target}
        }, None

    if cmd == "tell":
        if len(parts) < 3:
            return None, "Usage: tell <target_color|jid> <message>"
        target = parts[1]
        text = " ".join(parts[2:])
        return {
            "action": "SEND_AGENT",
            "label": f"Tell {target}",
            "target": target,
            "text": text
        }, None

    if cmd in {"help", "?"}:
        return {"action": "HELP"}, None

    return None, "Unknown command. Type 'help'."


async def cli_loop(agent):
    print(HELP_TEXT)
    while True:
        try:
            line = await asyncio.to_thread(input, f"{agent.color}> ")
        except EOFError:
            break
        except KeyboardInterrupt:
            break

        line = line.strip()
        if not line:
            continue

        if line.lower() in {"quit", "exit"}:
            break

        step, error = parse_command(line)
        if error:
            print(error)
            continue

        if step.get("action") == "HELP":
            print(HELP_TEXT)
            continue

        await agent.command_queue.put(step)

    print("[CLI] Stopping agent...")
    await agent.stop()


async def main():
    if len(sys.argv) < 2:
        print("Usage: python run_agent.py <color> [env_jid] [--bdi]")
        sys.exit(1)

    args = sys.argv[1:]
    color = args[0].lower()
    env_jid = "environment@localhost"
    bdi = False

    for arg in args[1:]:
        if arg == "--bdi":
            bdi = True
        else:
            env_jid = arg
    jid = f"{color}@localhost"
    password = "password"

    agent = CognitiveAgent(jid, password, color, env_jid, grid_size=(0, 0), manual=not bdi, bdi=bdi)

    print(f"[AGENT] Starting {jid} -> {env_jid}")
    await agent.start()

    try:
        if bdi:
            while True:
                await asyncio.sleep(1)
        else:
            await cli_loop(agent)
    finally:
        if agent.is_alive():
            await agent.stop()


if __name__ == "__main__":
    asyncio.run(main())
