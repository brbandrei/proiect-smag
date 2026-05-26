import sys
import os

# Import global variables
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from global_vars import BASE_DIR, AGENTS_DIR, TESTS_DIR

from spade.agent import Agent
from spade.behaviour import CyclicBehaviour
from spade.message import Message
from spade.template import Template
import asyncio
import json
import time


class CognitiveAgent(Agent):
    def __init__(self, jid, password, color, env_jid, grid_size, script=None, step_delay=0.6, manual=False, bdi=False):
        super().__init__(jid, password, verify_security=False)
        self.color = color
        self.env_jid = env_jid
        self.grid_size = grid_size
        self.script = script or []
        self.step_delay = step_delay
        self.manual = manual
        self.bdi = bdi
        self.command_queue = asyncio.Queue() if manual else None

        # Local state
        self.state = None
        self.operation_log = []

    def _format_payload(self, payload):
        try:
            return json.dumps(payload, ensure_ascii=True)
        except TypeError:
            return str(payload)

    def _log_tx(self, target, payload):
        print(f"[AGENT][{self.color}] -> {target}: {self._format_payload(payload)}")

    def _log_rx(self, sender, status, payload):
        print(f"[AGENT][{self.color}] <- {sender} {status}: {self._format_payload(payload)}")

    def _log_step(self, step_no, label, status, detail):
        entry = {
            "step": step_no,
            "label": label,
            "status": status,
            "detail": detail,
            "time": time.time()
        }
        self.operation_log.append(entry)
        print(f"[DEMO][{self.color}] {step_no:02d} {label} -> {status}: {detail}")

    def _normalize_jid(self, target):
        return target if "@" in target else f"{target}@localhost"

    async def send_agent_message(self, target, payload):
        target_jid = self._normalize_jid(target)
        msg = Message(to=target_jid)
        msg.set_metadata("performative", "inform")
        msg.set_metadata("channel", "agent")
        msg.body = json.dumps(payload, ensure_ascii=True)

        self._log_tx(target_jid, payload)
        await self.send(msg)

    class ManualControl(CyclicBehaviour):
        """Wait for commands from stdin (via queue) and execute them."""

        async def on_start(self):
            self.step_no = 0

        async def run(self):
            if not self.agent.command_queue:
                await asyncio.sleep(1)
                return

            try:
                step = await asyncio.wait_for(self.agent.command_queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                return

            if step is None:
                return

            self.step_no += 1
            label = step.get("label", step.get("action", "STEP"))
            action = step.get("action")

            if action == "GET_STATE":
                status, detail = await self._get_state()
            elif action == "APPLY":
                status, detail = await self._apply(step.get("operation", {}))
            elif action == "SEND_AGENT":
                status, detail = await self._send_agent_message(step)
            else:
                status, detail = "ERROR", f"Unknown action: {action}"

            self.agent._log_step(self.step_no, label, status, detail)

        async def _get_state(self):
            msg = Message(to=self.agent.env_jid)
            msg.set_metadata("performative", "request")
            payload = {"type": "GET_STATE"}
            msg.body = json.dumps(payload)

            self.agent._log_tx(self.agent.env_jid, payload)

            await self.send(msg)
            reply = await self.receive(timeout=5)
            if not reply:
                self.agent._log_rx(self.agent.env_jid, "NO_REPLY", "No response")
                return "NO_REPLY", "No response"

            try:
                self.agent.state = json.loads(reply.body)
            except json.JSONDecodeError:
                self.agent.state = None

            state = self.agent.state or {}
            summary = {
                "agents": list(state.get("agents", {}).keys()),
                "tiles": len(state.get("tiles", [])),
                "holes": len(state.get("holes", [])),
                "obstacles": len(state.get("obstacles", []))
            }
            status = reply.metadata.get("status", "SUCCESS") if reply.metadata else "SUCCESS"
            self.agent._log_rx(reply.sender, status, {"type": "GET_STATE_REPLY", "summary": summary})

            return "SUCCESS", "State received"

        async def _apply(self, operation):
            msg = Message(to=self.agent.env_jid)
            msg.set_metadata("performative", "request")
            payload = {"type": "APPLY", "operation": operation}
            msg.body = json.dumps(payload)

            self.agent._log_tx(self.agent.env_jid, payload)

            await self.send(msg)
            reply = await self.receive(timeout=5)
            if not reply:
                self.agent._log_rx(self.agent.env_jid, "NO_REPLY", "No response")
                return "NO_REPLY", "No response"

            status = reply.metadata.get("status", "SUCCESS") if reply.metadata else "SUCCESS"
            try:
                result = json.loads(reply.body)
            except json.JSONDecodeError:
                result = reply.body

            self.agent._log_rx(reply.sender, status, result)

            return status, result

        async def _send_agent_message(self, step):
            target = step.get("target")
            text = step.get("text", "")
            if not target:
                return "ERROR", "Missing target"

            payload = {
                "type": "AGENT_MSG",
                "from": self.agent.color,
                "text": text,
                "time": time.time()
            }

            # Send using the behaviour's send (agent object does not expose send)
            target_jid = self.agent._normalize_jid(target)
            msg = Message(to=target_jid)
            msg.set_metadata("performative", "inform")
            msg.set_metadata("channel", "agent")
            msg.body = json.dumps(payload)

            self.agent._log_tx(target_jid, payload)
            await self.send(msg)
            return "SENT", f"Message sent to {target}"

    class AgentInbox(CyclicBehaviour):
        async def run(self):
            msg = await self.receive(timeout=1)
            if not msg:
                return

            try:
                payload = json.loads(msg.body)
            except json.JSONDecodeError:
                payload = msg.body

            self.agent._log_rx(msg.sender, "MSG", payload)

    class BDIAgent(CyclicBehaviour):
        async def on_start(self):
            self.step_no = 0
            self.intentions = []
            self.state_fetched_without_op = False

        async def run(self):
            if not self.intentions:
                if self.state_fetched_without_op:
                    await asyncio.sleep(self.agent.step_delay)
                    return

                state = await self._get_state()
                self.state_fetched_without_op = True
                if not state:
                    await asyncio.sleep(self.agent.step_delay)
                    return

                self.intentions = self._deliberate_and_plan(state)

            if not self.intentions:
                await asyncio.sleep(self.agent.step_delay)
                return

            operation = self.intentions.pop(0)
            self.step_no += 1
            status, detail = await self._apply(operation)
            self.agent._log_step(self.step_no, operation.get("type", "APPLY"), status, detail)
            if status != "SUCCESS":
                # World changed or operation failed: discard stale plan and re-evaluate from fresh state.
                self.intentions = []
            self.state_fetched_without_op = False
            await asyncio.sleep(self.agent.step_delay)

        async def _get_state(self):
            msg = Message(to=self.agent.env_jid)
            msg.set_metadata("performative", "request")
            payload = {"type": "GET_STATE"}
            msg.body = json.dumps(payload)

            self.agent._log_tx(self.agent.env_jid, payload)

            await self.send(msg)
            reply = await self.receive(timeout=5)
            if not reply:
                self.agent._log_rx(self.agent.env_jid, "NO_REPLY", "No response")
                return None

            try:
                self.agent.state = json.loads(reply.body)
            except json.JSONDecodeError:
                self.agent.state = None

            return self.agent.state

        async def _apply(self, operation):
            msg = Message(to=self.agent.env_jid)
            msg.set_metadata("performative", "request")
            payload = {"type": "APPLY", "operation": operation}
            msg.body = json.dumps(payload)

            self.agent._log_tx(self.agent.env_jid, payload)

            await self.send(msg)
            reply = await self.receive(timeout=5)
            if not reply:
                self.agent._log_rx(self.agent.env_jid, "NO_REPLY", "No response")
                return "NO_REPLY", "No response"

            status = reply.metadata.get("status", "SUCCESS") if reply.metadata else "SUCCESS"
            try:
                result = json.loads(reply.body)
            except json.JSONDecodeError:
                result = reply.body

            self.agent._log_rx(reply.sender, status, result)
            return status, result

        def _deliberate_and_plan(self, state):
            beliefs = self._build_beliefs(state)
            desires = self._generate_desires(beliefs)
            intention = self._select_intention(desires)
            return self._plan_intention(intention, beliefs)

        def _build_beliefs(self, state):
            agent_info = state.get("agents", {}).get(self.agent.color)
            pos = self._normalize_pos(agent_info.get("pos")) if agent_info else None
            carrying = agent_info.get("carrying") if agent_info else None

            grid_size = state.get("grid_size") or self.agent.grid_size
            if grid_size and grid_size != self.agent.grid_size:
                self.agent.grid_size = tuple(grid_size)

            tiles = state.get("tiles", [])
            holes = state.get("holes", [])
            obstacles = set(self._normalize_pos(p) for p in state.get("obstacles", []))
            blocked = self._compute_blocked(obstacles, holes)

            return {
                "pos": pos,
                "carrying": carrying,
                "tiles": tiles,
                "holes": holes,
                "blocked": blocked
            }

        def _generate_desires(self, beliefs):
            desires = []
            has_tile = any(
                tile.get("color") == self.agent.color and tile.get("count", 0) > 0
                for tile in beliefs.get("tiles", [])
            )
            has_hole = any(
                hole.get("color") == self.agent.color and hole.get("depth", 0) > 0
                for hole in beliefs.get("holes", [])
            )

            if beliefs.get("carrying") and has_hole:
                desires.append({"type": "FILL_HOLE", "color": self.agent.color})
            elif not beliefs.get("carrying") and has_tile:
                desires.append({"type": "GET_TILE", "color": self.agent.color})
            return desires

        def _select_intention(self, desires):
            return desires[0] if desires else None

        def _plan_intention(self, intention, beliefs):
            if not intention:
                return []

            pos = beliefs.get("pos")
            if pos is None:
                return []

            blocked = beliefs.get("blocked", set())
            if intention["type"] == "GET_TILE":
                targets = [
                    self._normalize_pos(t.get("pos"))
                    for t in beliefs.get("tiles", [])
                    if t.get("color") == intention["color"] and t.get("count", 0) > 0
                ]
                path = self._bfs_path(pos, targets, blocked)
                if path:
                    return self._moves_from_path(pos, path) + [{"type": "PICK", "tile_color": intention["color"]}]
            elif intention["type"] == "FILL_HOLE":
                target_adj, use_dir = self._nearest_hole_adj(pos, beliefs.get("holes", []), blocked)
                if target_adj and use_dir:
                    path = self._bfs_path(pos, [target_adj], blocked)
                    if path:
                        return self._moves_from_path(pos, path) + [{"type": "USE_TILE", "direction": use_dir}]
            return []

        def _normalize_pos(self, pos):
            if pos is None:
                return None
            return tuple(pos)

        def _compute_blocked(self, obstacles, holes):
            blocked = set(obstacles)
            for hole in holes:
                if hole.get("depth", 0) > 0:
                    blocked.add(self._normalize_pos(hole.get("pos")))
            return blocked

        def _in_bounds(self, pos):
            width, height = self.agent.grid_size
            x, y = pos
            return 0 <= x < width and 0 <= y < height

        def _bfs_path(self, start, goals, blocked):
            if not goals:
                return []

            goal_set = set(goals)
            queue = [start]
            parents = {start: None}
            idx = 0

            while idx < len(queue):
                current = queue[idx]
                idx += 1
                if current in goal_set:
                    return self._reconstruct_path(parents, current)

                for direction, (dx, dy) in self._directions().items():
                    nxt = (current[0] + dx, current[1] + dy)
                    if nxt in parents:
                        continue
                    if not self._in_bounds(nxt):
                        continue
                    if nxt in blocked:
                        continue
                    parents[nxt] = current
                    queue.append(nxt)

            return []

        def _reconstruct_path(self, parents, end):
            path = []
            current = end
            while current is not None:
                path.append(current)
                current = parents[current]
            path.reverse()
            return path

        def _moves_from_path(self, start, path):
            moves = []
            current = start
            for nxt in path[1:]:
                dx = nxt[0] - current[0]
                dy = nxt[1] - current[1]
                direction = self._dir_from_delta(dx, dy)
                if direction:
                    moves.append({"type": "MOVE", "direction": direction})
                current = nxt
            return moves

        def _dir_from_delta(self, dx, dy):
            mapping = {
                (0, -1): "NORTH",
                (0, 1): "SOUTH",
                (1, 0): "EAST",
                (-1, 0): "WEST"
            }
            return mapping.get((dx, dy))

        def _directions(self):
            return {
                "NORTH": (0, -1),
                "SOUTH": (0, 1),
                "EAST": (1, 0),
                "WEST": (-1, 0)
            }

        def _nearest_hole_adj(self, start, holes, blocked):
            candidates = []
            for hole in holes:
                if hole.get("color") != self.agent.color or hole.get("depth", 0) <= 0:
                    continue
                hole_pos = self._normalize_pos(hole.get("pos"))
                for direction, (dx, dy) in self._directions().items():
                    adj = (hole_pos[0] + dx, hole_pos[1] + dy)
                    if not self._in_bounds(adj):
                        continue
                    if adj in blocked:
                        continue
                    candidates.append((adj, self._opposite_dir(direction)))

            if not candidates:
                return None, None

            adj_positions = [c[0] for c in candidates]
            path = self._bfs_path(start, adj_positions, blocked)
            if not path:
                return None, None

            target = path[-1]
            for adj, use_dir in candidates:
                if adj == target:
                    return adj, use_dir

            return None, None

        def _opposite_dir(self, direction):
            return {
                "NORTH": "SOUTH",
                "SOUTH": "NORTH",
                "EAST": "WEST",
                "WEST": "EAST"
            }.get(direction)

        def _fallback_move(self, pos, blocked):
            for direction, (dx, dy) in self._directions().items():
                nxt = (pos[0] + dx, pos[1] + dy)
                if not self._in_bounds(nxt):
                    continue
                if nxt in blocked:
                    continue
                return {"type": "MOVE", "direction": direction}
            return None

    class IdleBehaviour(CyclicBehaviour):
        async def run(self):
            await asyncio.sleep(1)

    async def setup(self):
        print(f"Agent {self.color} a pornit la JID: {self.jid}")
        self.add_behaviour(self.AgentInbox(), Template(metadata={"channel": "agent"}))
        if self.bdi:
            self.add_behaviour(self.BDIAgent(), Template(metadata={"channel": "env"}))
        elif self.script:
            self.add_behaviour(self.ScriptedDemo())
        elif self.manual:
            self.add_behaviour(self.ManualControl(), Template(metadata={"channel": "env"}))
        else:
            self.add_behaviour(self.IdleBehaviour())
