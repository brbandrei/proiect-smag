import sys
import os

# Import global variables
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from global_vars import BASE_DIR, AGENTS_DIR, TESTS_DIR

from spade.agent import Agent
from spade.behaviour import CyclicBehaviour
from spade.message import Message
import asyncio
import time
import json


class EnvironmentAgent(Agent):
    def __init__(self, jid, password, config):
        super().__init__(jid, password, verify_security=False)
        self.config = config
        self.t_op = config["t_op"] / 1000.0 
        self.grid_size = config["grid_size"]
        
        self.agents_state = {
            color: {"pos": pos, "points": 0, "carrying": None}
            for color, pos in zip(config["agent_colors"], config["agent_positions"])
        }
        self.tiles = config["tiles"]
        self.holes = config["holes"]
        self.obstacles = set(config["obstacles"])

    def _format_payload(self, payload):
        try:
            return json.dumps(payload, ensure_ascii=True)
        except TypeError:
            return str(payload)

    def _log_rx(self, sender, payload):
        print(f"[ENV] <- {sender}: {self._format_payload(payload)}")

    def _log_tx(self, receiver, status, payload):
        print(f"[ENV] -> {receiver} {status}: {self._format_payload(payload)}")

    def _print_grid(self):
        width, height = self.grid_size
        grid = [["." for _ in range(width)] for _ in range(height)]

        for x, y in self.obstacles:
            if 0 <= x < width and 0 <= y < height:
                grid[y][x] = "#"

        for hole in self.holes:
            x, y = hole["pos"]
            if 0 <= x < width and 0 <= y < height:
                grid[y][x] = f"H{hole['depth']}"

        for tile in self.tiles:
            x, y = tile["pos"]
            if 0 <= x < width and 0 <= y < height:
                if grid[y][x] == ".":
                    grid[y][x] = f"T{tile['count']}"

        for color, agent_state in self.agents_state.items():
            x, y = agent_state["pos"]
            if 0 <= x < width and 0 <= y < height:
                carry = agent_state["carrying"]
                carry_mark = carry[0].upper() if carry else "-"
                grid[y][x] = f"{color[0].upper()}{carry_mark}"

        print("\n[ENV] Grid:")
        print("  ", end="")
        for x in range(width):
            print(f"{x:4}", end="")
        print()

        for y in range(height):
            print(f"{y}: ", end="")
            for x in range(width):
                cell = str(grid[y][x])
                print(f"{cell:>4}", end="")
            print()
        print()

    class ProcessOperations(CyclicBehaviour):
        async def run(self):
            msg = await self.receive(timeout=10)
            if msg:
                content = json.loads(msg.body)
                op_type = content.get("type")

                self.agent._log_rx(msg.sender, content)
                
                if op_type == "GET_STATE":
                    await self._handle_get_state(msg)
                elif op_type == "APPLY":
                    await self._handle_apply(msg, content)

                self.agent._print_grid()

        async def _handle_get_state(self, msg):
            """Returnează starea completă a mediului"""
            summary = {
                "agents": list(self.agent.agents_state.keys()),
                "tiles": len(self.agent.tiles),
                "holes": len(self.agent.holes),
                "obstacles": len(self.agent.obstacles)
            }
            self.agent._log_tx(msg.sender, "SUCCESS", {"type": "GET_STATE_REPLY", "summary": summary})
            reply = msg.make_reply()
            reply.metadata = {"status": "SUCCESS", "channel": "env"}
            reply.body = json.dumps(self.agent.get_full_state())
            await self.send(reply)

        async def _handle_apply(self, msg, content):
            """Aplică o operație cu validare prealabilă"""
            op = content.get("operation")

            is_valid, error_msg = self.agent.validate_operation(msg.sender, op)
            if not is_valid:
                reply = msg.make_reply()
                reply.metadata = {"status": "FAILURE", "channel": "env"}
                reply.body = error_msg
                self.agent._log_tx(msg.sender, "FAILURE", {"error": error_msg, "operation": op})
                await self.send(reply)
                return

            await asyncio.sleep(self.agent.t_op)
            result = self.agent.apply_operation(msg.sender, op)
            reply = msg.make_reply()
            reply.metadata = {"status": "SUCCESS", "channel": "env"}
            reply.body = json.dumps(result)
            self.agent._log_tx(msg.sender, "SUCCESS", result)
            await self.send(reply)

    async def setup(self):
        print(f"Mediul a pornit la JID: {self.jid}")
        self.add_behaviour(self.ProcessOperations())

    def get_full_state(self):
        """Returnează întreaga stare a mediului"""
        return {
            "agents": self.agents_state,
            "tiles": self.tiles,
            "holes": self.holes,
            "obstacles": list(self.obstacles),
            "grid_size": self.grid_size
        }

    def validate_operation(self, sender, op):
        """Verifică dacă operația este posibilă (ex: nu intri în obstacole)"""
        agent_color = str(sender).split("@")[0]
        agent_info = self.agents_state.get(agent_color)
        
        if not agent_info:
            return False, f"Agent {agent_color} not found"
        
        op_type = op.get("type")
        
        if op_type == "MOVE":
            return self._validate_move(agent_info, op)
        elif op_type == "PICK":
            return self._validate_pick(agent_info, op)
        elif op_type == "DROP":
            return self._validate_drop(agent_info, op)
        elif op_type == "USE_TILE":
            return self._validate_use_tile(agent_info, op)
        elif op_type == "TRANSFER_POINTS":
            return self._validate_transfer_points(agent_info, op)
        else:
            return False, f"Unknown operation type: {op_type}"

    def apply_operation(self, sender, op):
        """Modifică starea mediului după validare"""
        agent_color = str(sender).split("@")[0]
        op_type = op.get("type")
        
        result = {"status": "success", "operation": op_type}
        
        if op_type == "MOVE":
            result.update(self._apply_move(agent_color, op))
        elif op_type == "PICK":
            result.update(self._apply_pick(agent_color, op))
        elif op_type == "DROP":
            result.update(self._apply_drop(agent_color, op))
        elif op_type == "USE_TILE":
            result.update(self._apply_use_tile(agent_color, op))
        elif op_type == "TRANSFER_POINTS":
            result.update(self._apply_transfer_points(agent_color, op))
        
        return result

    # ========== VALIDARE OPERAȚII ==========
    
    def _validate_move(self, agent_info, op):
        """Validează mișcarea agentului"""
        direction = op.get("direction")
        x, y = agent_info["pos"]
        
        # Calculeaza noua poziție
        dx, dy = {"NORTH": (0, -1), "SOUTH": (0, 1), "EAST": (1, 0), "WEST": (-1, 0)}.get(direction, (0, 0))
        new_x, new_y = x + dx, y + dy
        
        # Verifică limitele grilei
        if not (0 <= new_x < self.grid_size[0] and 0 <= new_y < self.grid_size[1]):
            return False, f"Out of grid bounds: ({new_x}, {new_y})"
        
        # Verifică obstacole
        if (new_x, new_y) in self.obstacles:
            return False, f"Obstacle at ({new_x}, {new_y})"
        
        # Verifică gropi cu adâncime > 0
        for hole in self.holes:
            if hole["pos"] == (new_x, new_y) and hole["depth"] > 0:
                return False, f"Cannot enter hole with depth {hole['depth']} at ({new_x}, {new_y})"
        
        return True, ""

    def _validate_pick(self, agent_info, op):
        """Validează preluarea unei dale"""
        tile_color = op.get("tile_color")
        x, y = agent_info["pos"]
        
        # Verifică dacă agentul transportă deja ceva
        if agent_info["carrying"] is not None:
            return False, f"Agent already carries {agent_info['carrying']}"
        
        # Verifică dacă există dală cu culoarea cerută în celula curentă
        for tile in self.tiles:
            if tile["pos"] == (x, y) and tile["color"] == tile_color and tile["count"] > 0:
                return True, ""
        
        return False, f"No tile of color {tile_color} at ({x}, {y})"

    def _validate_drop(self, agent_info, op):
        """Validează lasarea unei dale"""
        if agent_info["carrying"] is None:
            return False, "Agent is not carrying a tile"
        return True, ""

    def _validate_use_tile(self, agent_info, op):
        """Validează folosirea unei dale pe o groază"""
        direction = op.get("direction")
        x, y = agent_info["pos"]
        
        # Verifică dacă agentul transportă o dală
        if agent_info["carrying"] is None:
            return False, "Agent is not carrying a tile"
        
        # Calculeaza poziția gropii
        dx, dy = {"NORTH": (0, -1), "SOUTH": (0, 1), "EAST": (1, 0), "WEST": (-1, 0)}.get(direction, (0, 0))
        hole_x, hole_y = x + dx, y + dy
        
        # Verifică dacă există groază la acea poziție cu adâncime > 0
        for hole in self.holes:
            if hole["pos"] == (hole_x, hole_y) and hole["depth"] > 0:
                return True, ""
        
        return False, f"No hole to fill in direction {direction}"

    def _validate_transfer_points(self, agent_info, op):
        """Validează transferarea de puncte"""
        points = op.get("points", 0)
        
        if agent_info["points"] < points:
            return False, f"Agent has only {agent_info['points']} points, cannot transfer {points}"
        
        return True, ""

    # ========== APLICARE OPERAȚII ==========
    
    def _apply_move(self, agent_color, op):
        """Aplică mișcarea agentului"""
        direction = op.get("direction")
        x, y = self.agents_state[agent_color]["pos"]
        
        dx, dy = {"NORTH": (0, -1), "SOUTH": (0, 1), "EAST": (1, 0), "WEST": (-1, 0)}.get(direction, (0, 0))
        new_x, new_y = x + dx, y + dy
        
        self.agents_state[agent_color]["pos"] = (new_x, new_y)
        return {"agent": agent_color, "new_pos": (new_x, new_y)}

    def _apply_pick(self, agent_color, op):
        """Aplică preluarea unei dale"""
        tile_color = op.get("tile_color")
        x, y = self.agents_state[agent_color]["pos"]
        
        # Găsește și elimină dala din tile-uri
        for tile in self.tiles:
            if tile["pos"] == (x, y) and tile["color"] == tile_color and tile["count"] > 0:
                tile["count"] -= 1
                self.agents_state[agent_color]["carrying"] = tile_color
                return {"agent": agent_color, "tile": tile_color, "pos": (x, y)}
        
        return {"status": "error", "reason": "Tile not found"}

    def _apply_drop(self, agent_color, op):
        """Aplică lasarea unei dale"""
        tile_color = self.agents_state[agent_color]["carrying"]
        x, y = self.agents_state[agent_color]["pos"]
        
        # Adaugă dala la grămada din celula curentă
        for tile in self.tiles:
            if tile["pos"] == (x, y) and tile["color"] == tile_color:
                tile["count"] += 1
                self.agents_state[agent_color]["carrying"] = None
                return {"agent": agent_color, "tile": tile_color, "pos": (x, y)}
        
        # Dacă nu există grămadă cu aceasta culoare, creează una
        self.tiles.append({"count": 1, "color": tile_color, "pos": (x, y)})
        self.agents_state[agent_color]["carrying"] = None
        return {"agent": agent_color, "tile": tile_color, "pos": (x, y), "new_pile": True}

    def _apply_use_tile(self, agent_color, op):
        """Aplică folosirea unei dale pe o groază"""
        direction = op.get("direction")
        x, y = self.agents_state[agent_color]["pos"]
        tile_color = self.agents_state[agent_color]["carrying"]
        
        dx, dy = {"NORTH": (0, -1), "SOUTH": (0, 1), "EAST": (1, 0), "WEST": (-1, 0)}.get(direction, (0, 0))
        hole_x, hole_y = x + dx, y + dy
        
        points_earned = 0
        
        # Găsește și umple groaza
        for hole in self.holes:
            if hole["pos"] == (hole_x, hole_y):
                hole_color = hole["color"]
                hole["depth"] -= 1
                
                # Calculează puncte (doar dacă dala și groaza au aceeași culoare)
                if tile_color == hole_color and tile_color in self.agents_state:
                    points_earned = 10  # 10 puncte pentru fiecare dală
                    if hole["depth"] == 0:  # Bonus de 40 puncte dacă se umple groaza
                        points_earned = 50
                    
                    # Punctele merg la agentul cu culoarea same ca groaza
                    self.agents_state[tile_color]["points"] += points_earned
                
                self.agents_state[agent_color]["carrying"] = None
                return {
                    "agent": agent_color,
                    "tile": tile_color,
                    "hole": hole_color,
                    "hole_pos": (hole_x, hole_y),
                    "points_earned": points_earned,
                    "hole_filled": hole["depth"] == 0
                }
        
        return {"status": "error", "reason": "Hole not found"}

    def _apply_transfer_points(self, agent_color, op):
        """Aplică transferarea de puncte"""
        points = op.get("points", 0)
        target_agent = op.get("target_agent")
        
        self.agents_state[agent_color]["points"] -= points
        self.agents_state[target_agent]["points"] += points
        
        return {
            "from": agent_color,
            "to": target_agent,
            "points": points
        }


def parse_input_file(file_path):
    with open(file_path, 'r') as f:
        # Citim tot și împărțim după orice spațiu alb
        tokens = f.read().split()
    
    it = iter(tokens)
    
    # 1. Datele de bază: N, t, T, W, H
    n_agents = int(next(it))
    t_op = int(next(it))
    t_total = int(next(it))
    width = int(next(it))
    height = int(next(it))
    
    # 2. Culorile agenților
    agent_colors = [next(it) for _ in range(n_agents)]
    
    # 3. Pozițiile inițiale (perechi x, y)
    agent_positions = []
    for _ in range(n_agents):
        x = int(next(it))
        y = int(next(it))
        agent_positions.append((x, y))
        
    # 4. Obstacole, Dale și Gropi
    data = {
        "obstacles": [],
        "tiles": [],
        "holes": []
    }
    
    current_section = None
    while True:
        try:
            token = next(it)
            if token == "OBSTACLES":
                current_section = "obstacles"
                continue
            elif token == "TILES":
                current_section = "tiles"
                continue
            elif token == "HOLES":
                current_section = "holes"
                continue
            
            # Procesare în funcție de secțiune
            if current_section == "obstacles":
                x = int(token)
                y = int(next(it))
                data["obstacles"].append((x, y))
            
            elif current_section == "tiles":
                count = int(token)
                color = next(it)
                x = int(next(it))
                y = int(next(it))
                data["tiles"].append({"count": count, "color": color, "pos": (x, y)})
                
            elif current_section == "holes":
                depth = int(token)
                color = next(it)
                x = int(next(it))
                y = int(next(it))
                data["holes"].append({"depth": depth, "color": color, "pos": (x, y)})
                
        except StopIteration:
            break
            
    return {
        "n_agents": n_agents,
        "t_op": t_op,
        "t_total": t_total,
        "grid_size": (width, height),
        "agent_colors": agent_colors,
        "agent_positions": agent_positions,
        **data
    }