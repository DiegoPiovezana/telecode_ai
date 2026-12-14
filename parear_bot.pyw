"""Janela local de pareamento. Pode ser aberta pelo Explorer, sem ID na linha de comando."""

import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

ROOT = Path(__file__).resolve().parent


def pair(user_id):
    python = ROOT / ".venv" / "Scripts" / "python.exe"
    if not python.is_file():
        python = Path(sys.executable)
    result = subprocess.run(
        [str(python), "-B", str(ROOT / "run.py"), "--desktop", "--pair"], cwd=ROOT,
        input=(user_id + "\n").encode("ascii"), capture_output=True, timeout=35,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return result.returncode == 0


def main():
    root = tk.Tk()
    root.title("Telecode AI · Pareamento local")
    root.resizable(False, False)
    panel = ttk.Frame(root, padding=24)
    panel.grid()
    ttk.Label(panel, text="Conectar seu Telegram", font=("Segoe UI", 15, "bold")).grid(sticky="w")
    ttk.Label(panel, text="1. Envie /id na conversa privada com o seu bot.\n"
                         "2. Digite apenas o número que ele mostrou para você.\n"
                         "3. Confira o número antes de confirmar o acesso.",
              font=("Segoe UI", 10)).grid(sticky="w", pady=(12, 15))
    value = tk.StringVar()
    field = ttk.Entry(panel, textvariable=value, font=("Segoe UI", 13), width=36)
    field.grid(sticky="ew")
    ttk.Label(panel, text="Nunca cole aqui a chave do bot ou um código de login.",
              font=("Segoe UI", 9)).grid(sticky="w", pady=(6, 18))
    controls = ttk.Frame(panel)
    controls.grid(sticky="e")
    ttk.Button(controls, text="Cancelar", command=root.destroy).pack(side="left", padx=8)

    def confirm(event=None):
        number = value.get().strip()
        if not number.isascii() or not number.isdigit() or len(number) > 16 or not 0 < int(number) < 2**52:
            messagebox.showwarning("Número inválido", "Use apenas o ID numérico exibido pelo seu bot.")
            return
        if not messagebox.askyesno("Confirmar acesso",
                f"Permitir que o ID {number} consulte conversas pelo Telegram e envie textos confirmados quando a entrada estiver habilitada no PC?\n\n"
                "Abra somente conversas que você aceita enviar ao Telegram.", default="no"):
            return
        button.state(["disabled"])
        root.update_idletasks()
        try:
            ok = pair(number)
        except (OSError, subprocess.SubprocessError):
            ok = False
        if ok:
            messagebox.showinfo("Pareamento concluído", "Envie /chats ao bot para escolher uma conversa.")
            root.destroy()
        else:
            button.state(["!disabled"])
            messagebox.showerror("Pareamento não concluído",
                "Confira o login do Codex, o canal local e se já existe outro ID pareado.")

    button = ttk.Button(controls, text="Parear no PC", command=confirm)
    button.pack(side="left")
    root.bind("<Return>", confirm)
    root.bind("<Escape>", lambda event: root.destroy())
    field.focus_set()
    root.mainloop()


if __name__ == "__main__":
    main()
