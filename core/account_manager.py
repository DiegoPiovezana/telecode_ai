"""Account Manager for Codex CLI.

Handles:
- Multi-account storage and switching without losing chats/tasks.
- OAuth login flow initiation with direct and desktop-auth URLs.
- Callback interception and local forwarding to port 1455.
- Automatic token refresh via OpenAI OAuth endpoint.
- Account information extraction from JWT tokens.
"""

import os
import re
import json
import time
import base64
import logging
import urllib.request
import urllib.parse
import urllib.error
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple
from config import Config, ACCOUNTS_FILE

logger = logging.getLogger(__name__)

class AccountManager:
    def __init__(self):
        self.accounts_file = ACCOUNTS_FILE
        self.auth_file = Config.CODEX_AUTH_FILE
        self._pending_login_process: Optional[subprocess.Popen] = None
        self._pending_login_url: Optional[str] = None
        self._pending_login_state: Optional[str] = None
        self._pending_login_started_at: float = 0
        self._init_vault()

    def _init_vault(self) -> None:
        """Initialize accounts vault and import current ~/.codex/auth.json if present."""
        if not self.accounts_file.is_file():
            self._save_vault({"active_account": None, "accounts": {}})
        
        # Check if there is an existing auth.json not yet in vault
        vault = self._load_vault()
        if self.auth_file.is_file():
            try:
                with open(self.auth_file, "r", encoding="utf-8") as f:
                    auth_data = json.load(f)
                acc_info = self._extract_account_info(auth_data)
                if acc_info and acc_info.get("email"):
                    email = acc_info["email"]
                    if email not in vault.get("accounts", {}):
                        vault["accounts"][email] = {
                            "email": email,
                            "name": acc_info.get("name", "Codex User"),
                            "account_id": acc_info.get("account_id"),
                            "auth_data": auth_data,
                            "added_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                            "last_used": time.strftime("%Y-%m-%d %H:%M:%S")
                        }
                    vault["active_account"] = email
                    self._save_vault(vault)
            except Exception as e:
                logger.warning(f"Could not import initial auth.json: {e}")

    def _load_vault(self) -> Dict[str, Any]:
        if not self.accounts_file.is_file():
            return {"active_account": None, "accounts": {}}
        try:
            with open(self.accounts_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"active_account": None, "accounts": {}}

    def _save_vault(self, data: Dict[str, Any]) -> None:
        self.accounts_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.accounts_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    @staticmethod
    def _decode_jwt(token: str) -> Dict[str, Any]:
        """Decode payload of a JWT token without verification."""
        try:
            parts = token.split(".")
            if len(parts) >= 2:
                payload = parts[1] + "=" * (-len(parts[1]) % 4)
                return json.loads(base64.urlsafe_b64decode(payload.encode("utf-8")).decode("utf-8"))
        except Exception:
            pass
        return {}

    def _extract_account_info(self, auth_data: Dict[str, Any]) -> Dict[str, Any]:
        """Extract user metadata from Codex auth.json dictionary."""
        tokens = auth_data.get("tokens", {}) or {}
        id_token = tokens.get("id_token")
        access_token = tokens.get("access_token")
        
        info = {}
        if id_token:
            payload = self._decode_jwt(id_token)
            info["email"] = payload.get("email")
            info["name"] = payload.get("name")
            info["sub"] = payload.get("sub")
            info["exp"] = payload.get("exp")
        
        if not info.get("email") and access_token:
            payload = self._decode_jwt(access_token)
            info["email"] = payload.get("email") or payload.get("sub")
            info["exp"] = payload.get("exp")
            
        info["account_id"] = tokens.get("account_id") or tokens.get("login_owner_id")
        info["auth_mode"] = auth_data.get("auth_mode", "chatgpt")
        info["last_refresh"] = auth_data.get("last_refresh")
        return info

    def get_active_account(self) -> Optional[Dict[str, Any]]:
        """Return the current active account details."""
        vault = self._load_vault()
        
        # First check auth.json on disk
        if self.auth_file.is_file():
            try:
                with open(self.auth_file, "r", encoding="utf-8") as f:
                    auth_data = json.load(f)
                info = self._extract_account_info(auth_data)
                email = info.get("email")
                if email and email in vault.get("accounts", {}):
                    acc = vault["accounts"][email]
                    acc["is_active"] = True
                    acc["info"] = info
                    return acc
                elif email:
                    return {
                        "email": email,
                        "name": info.get("name", "Codex User"),
                        "account_id": info.get("account_id"),
                        "is_active": True,
                        "info": info
                    }
            except Exception as e:
                logger.error(f"Error reading auth.json: {e}")
        
        active_key = vault.get("active_account")
        if active_key and active_key in vault.get("accounts", {}):
            acc = vault["accounts"][active_key]
            acc["is_active"] = True
            return acc
        return None

    def list_accounts(self) -> List[Dict[str, Any]]:
        """List all accounts stored in the vault."""
        vault = self._load_vault()
        active = self.get_active_account()
        active_email = active.get("email") if active else None
        
        results = []
        for email, acc in vault.get("accounts", {}).items():
            acc_copy = dict(acc)
            acc_copy["is_active"] = (email == active_email)
            results.append(acc_copy)
        return results

    def start_login_flow(self) -> Dict[str, Any]:
        """Start the OAuth login process and return authorize URLs."""
        self.cancel_pending_login()
        
        logger.info("Spawning codex login to capture authorize URL...")
        proc = subprocess.Popen(
            ["codex", "login"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
        
        self._pending_login_process = proc
        self._pending_login_started_at = time.time()
        
        auth_url = None
        state_val = None
        
        start_wait = time.time()
        while time.time() - start_wait < 8:
            line = proc.stderr.readline()
            if not line:
                if proc.poll() is not None:
                    break
                time.sleep(0.1)
                continue
            line = line.strip()
            if "https://auth.openai.com/oauth/authorize" in line:
                auth_url = line
                break
                
        if not auth_url:
            self.cancel_pending_login()
            raise RuntimeError("Failed to obtain OAuth authorization URL from Codex CLI.")
            
        # Parse query params to get state
        try:
            parsed = urllib.parse.urlparse(auth_url)
            qs = urllib.parse.parse_qs(parsed.query)
            state_val = qs.get("state", [None])[0]
        except Exception:
            pass
            
        self._pending_login_url = auth_url
        self._pending_login_state = state_val
        
        # Build desktop-auth URL
        encoded_auth_url = urllib.parse.quote(auth_url, safe="")
        desktop_url = (
            f"https://chatgpt.com/codex/desktop-auth?authorize_url={encoded_auth_url}"
            f"&codex_streamlined_login=true"
        )
        
        return {
            "auth_url": auth_url,
            "desktop_url": desktop_url,
            "state": state_val,
            "port": Config.OAUTH_PORT
        }

    def cancel_pending_login(self) -> None:
        """Cancel and terminate any pending login subprocess."""
        if self._pending_login_process:
            try:
                self._pending_login_process.terminate()
                self._pending_login_process.wait(timeout=2)
            except Exception:
                try:
                    self._pending_login_process.kill()
                except Exception:
                    pass
            self._pending_login_process = None
        self._pending_login_url = None
        self._pending_login_state = None

    def process_callback(self, input_text: str) -> Dict[str, Any]:
        """
        Process redirect URL or code sent by the user from their phone.
        Forwards to http://127.0.0.1:1455/auth/callback?... and updates vault.
        """
        input_text = input_text.strip()
        
        # Extract code and state
        code = None
        state = None
        
        if "http://" in input_text or "https://" in input_text:
            parsed = urllib.parse.urlparse(input_text)
            qs = urllib.parse.parse_qs(parsed.query)
            code = qs.get("code", [None])[0]
            state = qs.get("state", [None])[0]
        else:
            # Check for code=... and state=... in raw text
            code_m = re.search(r"code=([a-zA-Z0-9_\-\.]+)", input_text)
            state_m = re.search(r"state=([a-zA-Z0-9_\-]+)", input_text)
            if code_m:
                code = code_m.group(1)
            if state_m:
                state = state_m.group(1)
            if not code and (input_text.startswith("ac_") or len(input_text) > 20):
                # User sent just the authorization code
                code = input_text
                
        if not code:
            raise ValueError("No OAuth authorization code found in message.")
            
        if not state:
            state = self._pending_login_state
            
        if not state:
            raise ValueError("Missing OAuth state parameter. Please restart login with /login.")

        # Build callback request to local login listener
        callback_url = f"http://127.0.0.1:{Config.OAUTH_PORT}/auth/callback?code={urllib.parse.quote(code)}&state={urllib.parse.quote(state)}"
        logger.info(f"Submitting OAuth callback to local listener: {callback_url[:50]}...")
        
        req = urllib.request.Request(
            callback_url,
            headers={"User-Agent": "Telegram-Codex-Bridge/1.0"}
        )
        
        response_code = 0
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                response_code = resp.status
        except urllib.error.HTTPError as he:
            response_code = he.code
            err_body = he.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Codex login callback failed (HTTP {response_code}): {err_body}")
        except Exception as e:
            # Check if auth.json was created anyway
            time.sleep(1)
            if not self.auth_file.is_file():
                raise RuntimeError(f"Could not connect to local login server: {e}")

        # Wait for codex login process to complete
        if self._pending_login_process:
            try:
                self._pending_login_process.wait(timeout=5)
            except Exception:
                pass
            self._pending_login_process = None

        time.sleep(0.5)
        
        # Read resulting auth.json
        if not self.auth_file.is_file():
            raise RuntimeError("Login did not produce ~/.codex/auth.json file.")
            
        with open(self.auth_file, "r", encoding="utf-8") as f:
            auth_data = json.load(f)
            
        info = self._extract_account_info(auth_data)
        email = info.get("email") or f"user_{int(time.time())}@codex"
        
        vault = self._load_vault()
        vault["accounts"][email] = {
            "email": email,
            "name": info.get("name", "Codex User"),
            "account_id": info.get("account_id"),
            "auth_data": auth_data,
            "added_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "last_used": time.strftime("%Y-%m-%d %H:%M:%S")
        }
        vault["active_account"] = email
        self._save_vault(vault)
        
        self._pending_login_url = None
        self._pending_login_state = None
        
        return {
            "success": True,
            "email": email,
            "name": info.get("name", "Codex User"),
            "account_id": info.get("account_id")
        }

    def switch_account(self, email: str) -> Dict[str, Any]:
        """Switch active account to a previously saved account."""
        vault = self._load_vault()
        accounts = vault.get("accounts", {})
        
        if email not in accounts:
            raise KeyError(f"Account '{email}' not found in saved accounts.")
            
        acc = accounts[email]
        auth_data = acc.get("auth_data", {})
        
        # Check token freshness and refresh if needed
        refreshed_auth = self.refresh_token_if_needed(auth_data)
        if refreshed_auth:
            auth_data = refreshed_auth
            acc["auth_data"] = auth_data
            
        acc["last_used"] = time.strftime("%Y-%m-%d %H:%M:%S")
        vault["active_account"] = email
        self._save_vault(vault)
        
        # Write to ~/.codex/auth.json
        self.auth_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.auth_file, "w", encoding="utf-8") as f:
            json.dump(auth_data, f, indent=2, ensure_ascii=False)
            
        info = self._extract_account_info(auth_data)
        return {
            "success": True,
            "email": email,
            "name": acc.get("name"),
            "account_id": acc.get("account_id"),
            "info": info
        }

    def remove_account(self, email: str) -> bool:
        """Remove an account from the vault."""
        vault = self._load_vault()
        if email in vault.get("accounts", {}):
            del vault["accounts"][email]
            if vault.get("active_account") == email:
                remaining = list(vault["accounts"].keys())
                vault["active_account"] = remaining[0] if remaining else None
            self._save_vault(vault)
            return True
        return False

    def refresh_token_if_needed(self, auth_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Refresh OAuth access token using refresh_token if close to expiration."""
        tokens = auth_data.get("tokens", {}) or {}
        refresh_token = tokens.get("refresh_token")
        if not refresh_token:
            return None
            
        access_token = tokens.get("access_token")
        should_refresh = False
        
        if access_token:
            payload = self._decode_jwt(access_token)
            exp = payload.get("exp")
            if exp and (exp - time.time()) < 300:  # Less than 5 mins remaining
                should_refresh = True
        else:
            should_refresh = True
            
        if not should_refresh:
            return None

        logger.info("Access token expired or expiring soon; refreshing with OpenAI...")
        post_data = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "client_id": Config.OPENAI_OAUTH_CLIENT_ID,
            "refresh_token": refresh_token
        }).encode("utf-8")
        
        req = urllib.request.Request(
            "https://auth.openai.com/oauth/token",
            data=post_data,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "Telegram-Codex-Bridge/1.0"
            }
        )
        
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                tokens["access_token"] = result.get("access_token", tokens.get("access_token"))
                if "refresh_token" in result:
                    tokens["refresh_token"] = result["refresh_token"]
                if "id_token" in result:
                    tokens["id_token"] = result["id_token"]
                auth_data["tokens"] = tokens
                auth_data["last_refresh"] = time.strftime("%Y-%m-%dT%H:%M:%SZ")
                logger.info("Successfully refreshed OAuth tokens.")
                return auth_data
        except Exception as e:
            logger.error(f"Failed to refresh OAuth token: {e}")
            return None
