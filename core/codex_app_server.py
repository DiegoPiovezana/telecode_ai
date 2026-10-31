"""Codex App-Server JSON-RPC Client over stdio.

Provides high-level async & sync interfaces to:
- Thread creation, resumption, listing, and reading
- Turn starting, steering, and interruption
- Real-time streaming deltas (agent message, plan, command outputs)
- Server-to-client approvals (command execution, patches, user input)
- Rate limits, token usage, and account info queries
"""

import sys
import json
import time
import queue
import logging
import threading
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional, List, Callable, Union

logger = logging.getLogger(__name__)

class CodexAppServerClient:
    def __init__(self, codex_bin: str = "codex"):
        self.codex_bin = codex_bin
        self.process: Optional[subprocess.Popen] = None
        self._req_counter = 0
        self._lock = threading.Lock()
        
        # Pending requests: id -> threading.Event + container
        self._pending_responses: Dict[str, Dict[str, Any]] = {}
        
        # Pending server requests (approvals, inputs): id -> request dict
        self.pending_server_requests: Dict[str, Dict[str, Any]] = {}
        
        # Event callbacks
        self.on_agent_message_delta: Optional[Callable[[str, str], None]] = None  # (thread_id, delta_text)
        self.on_plan_delta: Optional[Callable[[str, str], None]] = None           # (thread_id, delta_text)
        self.on_command_output_delta: Optional[Callable[[str, str], None]] = None # (thread_id, delta_text)
        self.on_turn_completed: Optional[Callable[[str, Dict[str, Any]], None]] = None # (thread_id, turn_data)
        self.on_server_request: Optional[Callable[[str, str, Dict[str, Any]], None]] = None # (req_id, method, params)
        self.on_turn_started: Optional[Callable[[str, Dict[str, Any]], None]] = None

        self._reader_thread: Optional[threading.Thread] = None
        self._is_running = False

    def start(self) -> None:
        """Start the app-server process and background reader."""
        with self._lock:
            if self.process and self.process.poll() is None:
                return
            
            logger.info("Spawning codex app-server --stdio...")
            self.process = subprocess.Popen(
                [self.codex_bin, "app-server", "--stdio"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1
            )
            self._is_running = True
            
            self._reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
            self._reader_thread.start()

        # Perform initialize handshake
        self.initialize()

    def stop(self) -> None:
        """Stop app-server process."""
        self._is_running = False
        with self._lock:
            if self.process:
                try:
                    self.process.terminate()
                    self.process.wait(timeout=2)
                except Exception:
                    try:
                        self.process.kill()
                    except Exception:
                        pass
                self.process = None

    def restart(self) -> None:
        self.stop()
        time.sleep(0.5)
        self.start()

    def _reader_loop(self) -> None:
        """Background thread reading JSON-RPC lines from stdout."""
        while self._is_running and self.process and self.process.stdout:
            try:
                line = self.process.stdout.readline()
                if not line:
                    if self.process.poll() is not None:
                        logger.warning("Codex app-server process terminated.")
                        break
                    time.sleep(0.05)
                    continue
                
                line = line.strip()
                if not line:
                    continue
                
                try:
                    msg = json.loads(line)
                except Exception as e:
                    logger.debug(f"Non-JSON line from app-server: {line[:100]}")
                    continue

                self._dispatch_message(msg)
            except Exception as e:
                logger.error(f"Error in reader loop: {e}")
                break

    def _dispatch_message(self, msg: Dict[str, Any]) -> None:
        """Route incoming JSON-RPC messages."""
        msg_id = str(msg.get("id")) if "id" in msg and msg.get("id") is not None else None
        method = msg.get("method")

        # 1. Is this a response to our client request?
        if msg_id and msg_id in self._pending_responses:
            holder = self._pending_responses[msg_id]
            holder["response"] = msg
            holder["event"].set()
            return

        # 2. Is this a Server-to-Client Request? (has id and method)
        if msg_id and method:
            self.pending_server_requests[msg_id] = msg
            logger.info(f"Received ServerRequest [{method}] ID={msg_id}")
            if self.on_server_request:
                try:
                    self.on_server_request(msg_id, method, msg.get("params", {}))
                except Exception as e:
                    logger.error(f"Error in on_server_request: {e}")
            return

        # 3. Server Notification (method without id)
        if method:
            self._handle_notification(method, msg.get("params", {}))

    def _handle_notification(self, method: str, params: Dict[str, Any]) -> None:
        """Handle server notifications."""
        thread_id = params.get("threadId") or params.get("thread_id") or ""
        
        if method == "item/agentMessage/delta":
            delta = params.get("delta", "")
            if self.on_agent_message_delta:
                self.on_agent_message_delta(thread_id, delta)

        elif method == "item/plan/delta":
            delta = params.get("delta", "")
            if self.on_plan_delta:
                self.on_plan_delta(thread_id, delta)

        elif method in ("command/exec/outputDelta", "item/commandExecution/outputDelta"):
            delta = params.get("outputDelta", "") or params.get("delta", "")
            if self.on_command_output_delta:
                self.on_command_output_delta(thread_id, delta)

        elif method == "turn/started":
            if self.on_turn_started:
                self.on_turn_started(thread_id, params)

        elif method == "turn/completed":
            if self.on_turn_completed:
                self.on_turn_completed(thread_id, params)

    def send_request(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 30.0) -> Any:
        """Send a JSON-RPC request and wait synchronously for the response."""
        self.start()
        with self._lock:
            self._req_counter += 1
            req_id = str(self._req_counter)
            
        event = threading.Event()
        holder = {"event": event, "response": None}
        self._pending_responses[req_id] = holder

        req_payload = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
            "params": params if params is not None else {}
        }

        try:
            raw = json.dumps(req_payload) + "\n"
            if not self.process or not self.process.stdin:
                raise RuntimeError("Codex app-server process stdin not available.")
            self.process.stdin.write(raw)
            self.process.stdin.flush()
        except Exception as e:
            self._pending_responses.pop(req_id, None)
            raise e

        # Wait for response
        finished = event.wait(timeout=timeout)
        self._pending_responses.pop(req_id, None)

        if not finished:
            raise TimeoutError(f"Request {method} (ID {req_id}) timed out after {timeout}s.")

        resp = holder["response"]
        if "error" in resp:
            err = resp["error"]
            code = err.get("code")
            msg = err.get("message", "Unknown error")
            raise RuntimeError(f"Codex error [{code}]: {msg}")

        return resp.get("result")

    def send_response(self, request_id: str, result: Dict[str, Any]) -> None:
        """Send a response to a Server-to-Client Request (such as approvals or inputs)."""
        self.pending_server_requests.pop(request_id, None)
        payload = {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": result
        }
        raw = json.dumps(payload) + "\n"
        with self._lock:
            if self.process and self.process.stdin:
                self.process.stdin.write(raw)
                self.process.stdin.flush()

    # --- Convenience RPC Methods ---

    def initialize(self) -> Dict[str, Any]:
        """Perform initialize handshake."""
        return self.send_request("initialize", {
            "clientInfo": {
                "name": "tg-codex-client",
                "version": "1.0.0"
            }
        }, timeout=10.0)

    def list_threads(self, limit: int = 20) -> List[Dict[str, Any]]:
        """List threads stored in Codex."""
        res = self.send_request("thread/list", {"limit": limit})
        return res.get("data", []) if isinstance(res, dict) else []

    def read_thread(self, thread_id: str, include_turns: bool = True) -> Dict[str, Any]:
        """Read full thread turns and messages."""
        return self.send_request("thread/read", {
            "threadId": thread_id,
            "includeTurns": include_turns
        })

    def start_thread(
        self,
        cwd: Optional[str] = None,
        model: Optional[str] = None,
        sandbox: Optional[str] = None,
        approval_policy: Optional[str] = None
    ) -> str:
        """Start a new thread and return its threadId."""
        params: Dict[str, Any] = {}
        if cwd:
            params["cwd"] = cwd
        if model:
            params["model"] = model
        if sandbox:
            params["sandbox"] = sandbox
        if approval_policy:
            params["approvalPolicy"] = approval_policy

        res = self.send_request("thread/start", params)
        if isinstance(res, dict) and "thread" in res:
            return res["thread"].get("id")
        elif isinstance(res, dict) and "id" in res:
            return res["id"]
        raise RuntimeError(f"Unexpected response from thread/start: {res}")

    def resume_thread(self, thread_id: str) -> Dict[str, Any]:
        """Resume an existing thread."""
        return self.send_request("thread/resume", {"threadId": thread_id})

    def start_turn(
        self,
        thread_id: str,
        text_input: Optional[str] = None,
        image_path: Optional[str] = None,
        cwd: Optional[str] = None,
        model: Optional[str] = None
    ) -> Dict[str, Any]:
        """Start a new turn in a thread."""
        inputs = []
        if text_input:
            inputs.append({"type": "text", "text": text_input})
        if image_path:
            inputs.append({"type": "localImage", "path": image_path})
            
        params: Dict[str, Any] = {
            "threadId": thread_id,
            "input": inputs
        }
        if cwd:
            params["cwd"] = cwd
        if model:
            params["model"] = model

        return self.send_request("turn/start", params, timeout=15.0)

    def steer_turn(self, thread_id: str, text_input: str) -> Dict[str, Any]:
        """Send mid-turn steering message."""
        return self.send_request("turn/steer", {
            "threadId": thread_id,
            "input": [{"type": "text", "text": text_input}]
        })

    def interrupt_turn(self, thread_id: str, turn_id: Optional[str] = None) -> Dict[str, Any]:
        """Interrupt and abort the currently executing turn."""
        params: Dict[str, Any] = {"threadId": thread_id}
        if turn_id:
            params["turnId"] = turn_id
        return self.send_request("turn/interrupt", params, timeout=10.0)

    def read_account(self) -> Dict[str, Any]:
        """Read current account status."""
        return self.send_request("account/read", {})

    def read_rate_limits(self) -> Dict[str, Any]:
        """Read account rate limits."""
        return self.send_request("account/rateLimits/read", None)

    def read_token_usage(self) -> Dict[str, Any]:
        """Read token usage breakdown."""
        return self.send_request("account/usage/read", None)

    def respond_approval(self, request_id: str, decision: str = "accept") -> None:
        """
        Respond to an approval request (accept, reject).
        decision: 'accept', 'reject'
        """
        self.send_response(request_id, {"decision": decision})

    def respond_user_input(self, request_id: str, answers: List[str]) -> None:
        """Respond to a ToolRequestUserInput request with answers list."""
        self.send_response(request_id, {"answers": answers})
