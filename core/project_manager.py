"""Gerencia projetos, pasta ativa e navegação pelo Telegram.
"""

import os
from pathlib import Path
from typing import List, Dict, Any, Optional, Union
from config import Config

class ProjectManager:
    def __init__(self):
        self._ensure_projects_initialized()

    def _ensure_projects_initialized(self) -> None:
        """Busca projetos nas pastas conhecidas."""
        state = Config.load_state()
        known = set(state.get("known_projects", []))

        # Verifica C:\DEV
        dev_root = Path("C:\\DEV")
        if dev_root.is_dir():
            try:
                for item in dev_root.iterdir():
                    if item.is_dir() and not item.name.startswith("."):
                        known.add(str(item.resolve()))
            except Exception:
                pass

        state["known_projects"] = sorted(list(known))
        if not state.get("active_project_dir"):
            state["active_project_dir"] = str(Config.DEFAULT_PROJECT_DIR if Config.DEFAULT_PROJECT_DIR.exists() else dev_root)
        Config.save_state(state)

    def get_active_project(self) -> Path:
        """Obtém a pasta do projeto ativo."""
        state = Config.load_state()
        active = state.get("active_project_dir")
        if active and Path(active).is_dir():
            return Path(active).resolve()
        return Path("C:\\DEV").resolve() if Path("C:\\DEV").is_dir() else Path.cwd().resolve()

    def set_active_project(self, path: Union[str, Path]) -> Path:
        """Ativa o projeto e o adiciona à lista."""
        p = Path(path).resolve()
        if not p.is_dir():
            raise NotADirectoryError(f"A pasta '{p}' não é válida.")
            
        state = Config.load_state()
        state["active_project_dir"] = str(p)
        known = set(state.get("known_projects", []))
        known.add(str(p))
        state["known_projects"] = sorted(list(known))
        Config.save_state(state)
        return p

    def list_known_projects(self) -> List[Dict[str, Any]]:
        """Lista projetos e indica o ativo."""
        state = Config.load_state()
        active = self.get_active_project()
        
        projects = []
        for p_str in state.get("known_projects", []):
            p = Path(p_str)
            if p.is_dir():
                projects.append({
                    "name": p.name,
                    "path": str(p),
                    "is_active": (p.resolve() == active.resolve())
                })
        return projects

    def browse_directory(self, path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
        """Lista subpastas e a pasta superior."""
        current = Path(path).resolve() if path else self.get_active_project()
        if not current.is_dir():
            current = self.get_active_project()

        subdirs = []
        try:
            for item in sorted(current.iterdir()):
                if item.is_dir() and not item.name.startswith("."):
                    subdirs.append(item.name)
        except Exception:
            pass

        parent = str(current.parent) if current.parent != current else None
        return {
            "current_path": str(current),
            "current_name": current.name,
            "parent_path": parent,
            "subdirectories": subdirs[:20]  # Limite de 20 itens no menu do Telegram
        }
