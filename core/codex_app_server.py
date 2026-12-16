"""Cliente JSON-RPC do Codex via stdio.

Gerencia conversas, turnos, eventos, aprovações e consultas de conta e uso.
"""

import sys
import os
import json
import time
import queue
import logging
import threading
import subprocess
import requests
from pathlib import Path
from typing import Dict, Any, Optional, List, Callable, Union
from config import Config

logger = logging.getLogger(__name__)

class CodexAppServerClient:
    def __init__(self, codex_bin: Optional[str] = None, *, codex_home: Optional[Path] = None,
                 config_overrides: Optional[List[str]] = None):
        self.codex_bin = codex_bin or Config.CODEX_BIN
        self.codex_home = Path(codex_home).resolve() if codex_home is not None else Config.CODEX_HOME
        self.config_overrides = config_overrides or []
        self.process: Optional[subprocess.Popen] = None
        self._req_counter = 0
        self._lock = threading.Lock()
        
        # Requisições pendentes: id -> threading.Event + resposta
        self._pending_responses: Dict[str, Dict[str, Any]] = {}
        
        # Requisições pendentes do servidor (aprovações e respostas): id -> requisição
        self.pending_server_requests: Dict[str, Dict[str, Any]] = {}
        
        # Funções chamadas nos eventos
        self.on_agent_message_delta: Optional[Callable[[str, str], None]] = None  # (thread_id, delta_text)
        self.on_plan_delta: Optional[Callable[[str, str], None]] = None           # (thread_id, delta_text)
        self.on_command_output_delta: Optional[Callable[[str, str], None]] = None # (thread_id, delta_text)
        self.on_turn_completed: Optional[Callable[[str, Dict[str, Any]], None]] = None # (thread_id, turn_data)
        self.on_server_request: Optional[Callable[[str, str, Dict[str, Any]], None]] = None # (req_id, method, params)
        self.on_turn_started: Optional[Callable[[str, Dict[str, Any]], None]] = None
        self.on_item_started = None
        self.on_item_completed = None
        self.on_reasoning_summary_delta = None
        self.on_login_completed = None

        self._reader_thread: Optional[threading.Thread] = None
        self._is_running = False
        self.loaded_threads = set()
        self.model_catalog_source = None

    def start(self) -> None:
        """Inicia o servidor e a leitura em segundo plano."""
        with self._lock:
            if self.process and self.process.poll() is None:
                return
            
            self.loaded_threads.clear()
            logger.info("Iniciando codex app-server --stdio...")
            command = [self.codex_bin, "app-server", "--stdio"]
            for override in self.config_overrides:
                command.extend(["-c", override])
            # Mantém credenciais e SQLite neste perfil, inclusive após reiniciar.
            # Fixa as permissões após os ajustes para preservar a política do bot.
            command.extend(["-c", f'sandbox_mode="{Config.DEFAULT_SANDBOX}"',
                            "-c", f'approval_policy="{Config.DEFAULT_APPROVAL_POLICY}"',
                            "-c", 'cli_auth_credentials_store="file"',
                            "-c", "sqlite_home=" + json.dumps(self.codex_home.as_posix())])
            environment = os.environ.copy()
            self.codex_home.mkdir(parents=True, exist_ok=True)
            environment["CODEX_HOME"] = str(self.codex_home)
            environment["CODEX_SQLITE_HOME"] = str(self.codex_home)
            for key in ("CODEX_ACCESS_TOKEN", "CODEX_API_KEY", "OPENAI_API_KEY",
                        "OPENAI_FEDERATION_RULE_ID", "OPENAI_IDENTITY_TOKEN_FILE",
                        "CODEX_THREAD_ID", "CODEX_TURN_ID", "TELEGRAM_BOT_TOKEN"):
                environment.pop(key, None)
            self.process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=environment
            )
            self._is_running = True
            
            self._reader_thread = threading.Thread(target=self._reader_loop, args=(self.process,), daemon=True)
            self._reader_thread.start()

        # Inicializa a comunicação com o servidor
        self.initialize()
        self.send_notification("initialized")

    def stop(self) -> None:
        """Encerra o servidor."""
        self.loaded_threads.clear()
        self._is_running = False
        process = None
        with self._lock:
            if self.process:
                process = self.process
                try:
                    self.process.terminate()
                    self.process.wait(timeout=2)
                except Exception:
                    try:
                        self.process.kill()
                        self.process.wait(timeout=2)
                    except Exception:
                        pass
                self.process = None
        if self._reader_thread and self._reader_thread is not threading.current_thread():
            self._reader_thread.join(timeout=2)
        if process:
            for pipe in (process.stdin, process.stdout):
                if pipe:
                    pipe.close()
        self.pending_server_requests.clear()

    def restart(self) -> None:
        self.stop()
        time.sleep(0.5)
        self.start()

    def _reader_loop(self, process=None) -> None:
        """Lê mensagens JSON-RPC em segundo plano pela saída padrão."""
        process = process or self.process
        while self._is_running and process and process is self.process and process.stdout:
            try:
                line = process.stdout.readline()
                if not line:
                    if process.poll() is not None:
                        logger.warning("Servidor do Codex encerrado.")
                        break
                    time.sleep(0.05)
                    continue
                
                line = line.strip()
                if not line:
                    continue
                
                try:
                    msg = json.loads(line)
                except Exception as e:
                    logger.debug(f"Linha sem JSON do servidor: {line[:100]}")
                    continue

                self._dispatch_message(msg)
            except Exception as e:
                logger.error(f"Erro na leitura do servidor: {e}")
                break

    def _dispatch_message(self, msg: Dict[str, Any]) -> None:
        """Encaminha mensagens JSON-RPC recebidas."""
        msg_id = str(msg.get("id")) if "id" in msg and msg.get("id") is not None else None
        method = msg.get("method")

        # 1. Resposta a uma requisição do cliente
        if msg_id and not method and msg_id in self._pending_responses:
            holder = self._pending_responses[msg_id]
            holder["response"] = msg
            holder["event"].set()
            return

        # 2. Requisição do servidor ao cliente (com id e método)
        if msg_id and method:
            self.pending_server_requests[msg_id] = msg
            logger.info(f"Requisição do servidor [{method}] ID={msg_id}")
            if self.on_server_request:
                try:
                    self.on_server_request(msg_id, method, msg.get("params", {}))
                except Exception as e:
                    logger.error(f"Erro em on_server_request: {e}")
            return

        # 3. Notificação do servidor (método sem id)
        if method:
            self._handle_notification(method, msg.get("params", {}))

    def _handle_notification(self, method: str, params: Dict[str, Any]) -> None:
        """Processa notificações do servidor."""
        thread_id = params.get("threadId") or params.get("thread_id") or ""
        
        if method == "account/login/completed":
            if self.on_login_completed:
                self.on_login_completed(params)

        elif method == "item/agentMessage/delta":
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

        elif method == "item/started":
            if self.on_item_started:
                self.on_item_started(thread_id, params.get("item", {}))

        elif method == "item/completed":
            if self.on_item_completed:
                self.on_item_completed(thread_id, params.get("item", {}))

        elif method == "item/reasoning/summaryTextDelta":
            if self.on_reasoning_summary_delta:
                self.on_reasoning_summary_delta(thread_id, params.get("delta", ""))

        elif method == "turn/started":
            if self.on_turn_started:
                self.on_turn_started(thread_id, params)

        elif method == "turn/completed":
            if self.on_turn_completed:
                self.on_turn_completed(thread_id, params)

    def send_request(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 30.0) -> Any:
        """Envia uma requisição JSON-RPC e aguarda a resposta."""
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
                raise RuntimeError("Entrada padrão do servidor Codex indisponível.")
            with self._lock:
                self.process.stdin.write(raw)
                self.process.stdin.flush()
        except Exception as e:
            self._pending_responses.pop(req_id, None)
            raise e

        # Aguarda a resposta
        finished = event.wait(timeout=timeout)
        self._pending_responses.pop(req_id, None)

        if not finished:
            raise TimeoutError(f"A requisição {method} (ID {req_id}) excedeu {timeout}s.")

        resp = holder["response"]
        if "error" in resp:
            err = resp["error"]
            code = err.get("code")
            msg = err.get("message", "Erro desconhecido")
            raise RuntimeError(f"Erro do Codex [{code}]: {msg}")

        return resp.get("result")

    def send_notification(self, method: str) -> None:
        with self._lock:
            if not self.process or not self.process.stdin:
                raise RuntimeError("Entrada padrão do servidor Codex indisponível.")
            self.process.stdin.write(json.dumps({"method": method}) + "\n")
            self.process.stdin.flush()

    def send_response(self, request_id: str, result: Dict[str, Any]) -> None:
        """Responde a uma requisição do servidor, como aprovação ou pergunta."""
        request = self.pending_server_requests.pop(request_id, None)
        if not request:
            raise ValueError("Solicitação expirada ou já respondida.")
        original_id = request["id"]
        payload = {
            "jsonrpc": "2.0",
            "id": original_id,
            "result": result
        }
        raw = json.dumps(payload) + "\n"
        with self._lock:
            if self.process and self.process.stdin:
                self.process.stdin.write(raw)
                self.process.stdin.flush()

    # --- Métodos RPC auxiliares ---

    def initialize(self) -> Dict[str, Any]:
        """Inicializa a comunicação com o servidor."""
        return self.send_request("initialize", {
            "clientInfo": {
                "name": "tg-codex-client",
                "version": "1.0.0"
            },
            "capabilities": {"experimentalApi": True}
        }, timeout=10.0)

    def list_threads(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Lista conversas salvas no Codex."""
        threads, cursor = [], None
        while len(threads) < limit:
            params = {"limit": min(100, limit - len(threads)), "sortKey": "updated_at", "sortDirection": "desc"}
            if cursor:
                params["cursor"] = cursor
            res = self.send_request("thread/list", params)
            if not isinstance(res, dict):
                break
            threads.extend(res.get("data", []))
            next_cursor = res.get("nextCursor")
            if not next_cursor or next_cursor == cursor:
                break
            cursor = next_cursor
        return threads

    def read_thread(self, thread_id: str, include_turns: bool = True) -> Dict[str, Any]:
        """Lê os turnos e mensagens da conversa."""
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
        """Inicia uma conversa com a política do perfil isolado."""
        params: Dict[str, Any] = {
            "sandbox": Config.DEFAULT_SANDBOX,
            "approvalPolicy": Config.DEFAULT_APPROVAL_POLICY,
        }
        if cwd:
            params["cwd"] = cwd
        if model:
            params["model"] = model
        res = self.send_request("thread/start", params)
        if isinstance(res, dict) and "thread" in res:
            thread_id = res["thread"].get("id")
            self.loaded_threads.add(thread_id)
            return thread_id
        elif isinstance(res, dict) and "id" in res:
            self.loaded_threads.add(res["id"])
            return res["id"]
        raise RuntimeError(f"Resposta inesperada de thread/start: {res}")

    def resume_thread(self, thread_id: str) -> Dict[str, Any]:
        """Retoma uma conversa com as permissões atuais."""
        result = self.send_request("thread/resume", {
            "threadId": thread_id,
            "sandbox": Config.DEFAULT_SANDBOX,
            "approvalPolicy": Config.DEFAULT_APPROVAL_POLICY,
        })
        self.loaded_threads.add(thread_id)
        return result

    def fork_thread(self, thread_id: str) -> Dict[str, Any]:
        result = self.send_request("thread/fork", {
            "threadId": thread_id,
            "sandbox": Config.DEFAULT_SANDBOX,
            "approvalPolicy": Config.DEFAULT_APPROVAL_POLICY,
        })
        self.loaded_threads.add(result["thread"]["id"])
        return result

    def start_turn(
        self,
        thread_id: str,
        text_input: Optional[str] = None,
        image_path: Optional[str] = None,
        cwd: Optional[str] = None,
        model: Optional[str] = None,
        sandbox: Optional[str] = None,
        approval_policy: Optional[str] = None,
        effort: Optional[str] = None,
        inputs: Optional[List[Dict[str, Any]]] = None,
        multi_agent: bool = False
    ) -> Dict[str, Any]:
        """Inicia um turno limitado ao projeto."""
        inputs = list(inputs or [])
        if text_input:
            inputs.append({"type": "text", "text": text_input})
        if image_path:
            inputs.append({"type": "localImage", "path": image_path})
            
        params: Dict[str, Any] = {
            "threadId": thread_id,
            "input": inputs,
            "approvalPolicy": Config.DEFAULT_APPROVAL_POLICY,
            "sandboxPolicy": {"type": "workspaceWrite", "networkAccess": False},
        }
        if multi_agent:
            params["additionalContext"] = {"telegram_agents": {"kind": "application", "value":
                "O usuário ativou o modo multiagente. Quando houver subtarefas independentes, "
                "use subagentes e coordene os resultados. Continue o trabalho pelos turnos desta conversa."}}
        if cwd:
            params["cwd"] = cwd
        if model:
            params["model"] = model

        if effort:
            params["effort"] = effort
        return self.send_request("turn/start", params, timeout=15.0)

    def steer_turn(self, thread_id: str, text_input: str, turn_id: Optional[str] = None, inputs=None) -> Dict[str, Any]:
        """Envia uma orientação durante o turno."""
        params: Dict[str, Any] = {
            "threadId": thread_id,
            "input": list(inputs or []) + ([{"type": "text", "text": text_input}] if text_input else [])
        }
        if turn_id:
            params["expectedTurnId"] = turn_id
        return self.send_request("turn/steer", params)

    def interrupt_turn(self, thread_id: str, turn_id: Optional[str] = None) -> Dict[str, Any]:
        """Interrompe o turno em execução."""
        params: Dict[str, Any] = {"threadId": thread_id}
        if turn_id:
            params["turnId"] = turn_id
        return self.send_request("turn/interrupt", params, timeout=10.0)

    def read_account(self) -> Dict[str, Any]:
        """Consulta a conta atual."""
        return self.send_request("account/read", {})

    def read_rate_limits(self) -> Dict[str, Any]:
        """Consulta os limites de uso da conta."""
        return self.send_request("account/rateLimits/read", None, timeout=10.0)

    def consume_reset_credit(self, idempotency_key: str, credit_id: Optional[str] = None) -> Dict[str, Any]:
        """Usa um crédito de renovação. Repetições exigem a mesma chave de idempotência."""
        if not idempotency_key or not idempotency_key.strip():
            raise ValueError("A renovação exige uma chave de idempotência")
        params = {"idempotencyKey": idempotency_key}
        if credit_id:
            params["creditId"] = credit_id
        return self.send_request("account/rateLimitResetCredit/consume", params)

    def read_token_usage(self) -> Dict[str, Any]:
        """Consulta o consumo de tokens."""
        return self.send_request("account/usage/read", None)

    def respond_approval(self, request_id: str, decision: str = "accept") -> None:
        """
        Responde a uma aprovação.
        decision: 'accept' (aceitar), 'reject' (recusar)
        """
        self.send_response(request_id, {"decision": "decline" if decision == "reject" else decision})

    def list_models(self) -> List[Dict[str, Any]]:
        """Consulta o catálogo atual da conta; usa o Codex como alternativa."""
        self.model_catalog_source = None
        try:
            models = self._list_account_models()
            self.model_catalog_source = "account"
            return models
        except Exception as e:
            # Não registra credenciais nem corpos das respostas de autenticação.
            logger.warning("Catálogo da conta indisponível (%s); consultando o Codex", type(e).__name__)
        try:
            models = self._list_rpc_models()
            self.model_catalog_source = "codex"
            return models
        except Exception as e:
            logger.warning("Catálogo do Codex indisponível (%s)", type(e).__name__)
        return []

    def _list_account_models(self) -> List[Dict[str, Any]]:
        """Lê a credencial ativa a cada consulta, inclusive após trocar conta."""
        auth = json.loads((self.codex_home / "auth.json").read_text(encoding="utf-8"))
        token = (auth.get("tokens") or {}).get("access_token")
        if not token:
            raise RuntimeError("Conta ChatGPT desconectada")
        response = requests.get(
            "https://api.openai.com/v1/models",
            headers={"Authorization": f"Bearer {token}"}, timeout=15,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
            raise ValueError("Catálogo da conta inválido")
        models = []
        for model in payload["models"]:
            if not isinstance(model, dict) or model.get("visibility") != "list" or not model.get("slug"):
                continue
            models.append(dict(
                model, id=model["slug"], model=model["slug"],
                displayName=model.get("display_name") or model["slug"],
                supportedReasoningEfforts=[
                    {"reasoningEffort": level["effort"], "description": level.get("description", "")}
                    for level in model.get("supported_reasoning_levels", [])
                    if isinstance(level, dict) and level.get("effort")
                ],
                defaultReasoningEffort=model.get("default_reasoning_level"),
            ))
        return models

    def _list_rpc_models(self) -> List[Dict[str, Any]]:
        """Percorre todas as páginas do catálogo fornecido pelo Codex."""
        models, cursor, seen = [], None, set()
        while True:
            params = {"limit": 100, "includeHidden": False}
            if cursor:
                params["cursor"] = cursor
            res = self.send_request("model/list", params, timeout=15.0)
            if isinstance(res, dict):
                page = res.get("data", res.get("models", []))
                next_cursor = res.get("nextCursor")
            elif isinstance(res, list):
                page, next_cursor = res, None
            else:
                raise ValueError("Catálogo do Codex inválido")
            if not isinstance(page, list):
                raise ValueError("Página de modelos inválida")
            models.extend(page)
            if not next_cursor:
                return models
            if next_cursor in seen:
                raise RuntimeError("Cursor de modelos repetido")
            seen.add(next_cursor)
            cursor = next_cursor

    def respond_user_input(self, request_id: str, answers: List[str]) -> None:
        """Responde às perguntas de ToolRequestUserInput."""
        request = self.pending_server_requests.get(request_id, {})
        questions = request.get("params", {}).get("questions", [])
        mapped = {q["id"]: {"answers": [answer]} for q, answer in zip(questions, answers)}
        self.send_response(request_id, {"answers": mapped})
