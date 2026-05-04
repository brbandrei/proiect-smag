import sys
import os

# Import global variables
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from global_vars import BASE_DIR, AGENTS_DIR, TESTS_DIR

from spade.agent import Agent
from spade.behaviour import CyclicBehaviour
from spade.message import Message
import asyncio
import json
import time


class CognitiveAgent(Agent):
    def __init__(self, jid, password, color, env_jid, grid_size, script=None, step_delay=0.6, manual=False):
        super().__init__(jid, password, verify_security=False)
        self.color = color
        self.env_jid = env_jid
        self.grid_size = grid_size
        self.script = script or []
        self.step_delay = step_delay
        self.manual = manual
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

    class IdleBehaviour(CyclicBehaviour):
        async def run(self):
            await asyncio.sleep(1)

    async def setup(self):
        print(f"Agent {self.color} a pornit la JID: {self.jid}")
        if self.script:
            self.add_behaviour(self.ScriptedDemo())
        elif self.manual:
            self.add_behaviour(self.ManualControl())
        else:
            self.add_behaviour(self.IdleBehaviour())
