import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
import threading
import os
import sys
import subprocess
import json
from pathlib import Path

class BotController:
    def __init__(self, root):
        self.root = root
        self.root.title("ATMS Autopilot - Professional Edition")
        self.root.geometry("700x600")
        self.root.configure(bg='#1e1e1e')
        
        # Check if bot process is running
        self.bot_process = None
        self.is_running = False
        
        self.create_widgets()
        self.load_config()
        
    def create_widgets(self):
        # Title
        title = tk.Label(self.root, text=" ATMS Autopilot", 
                        font=("Helvetica", 24, "bold"), bg='#1e1e1e', fg='#00ff88')
        title.pack(pady=20)
        
        # Config Frame
        config_frame = tk.Frame(self.root, bg='#2d2d2d')
        config_frame.pack(pady=10, padx=20, fill='both', expand=True)
        
        # Email
        tk.Label(config_frame, text="ATMS Email:", bg='#2d2d2d', fg='white').grid(row=0, column=0, sticky='w', pady=5, padx=5)
        self.email_entry = tk.Entry(config_frame, width=50)
        self.email_entry.grid(row=0, column=1, pady=5, padx=5)
        
        # Password
        tk.Label(config_frame, text="ATMS Password:", bg='#2d2d2d', fg='white').grid(row=1, column=0, sticky='w', pady=5, padx=5)
        self.password_entry = tk.Entry(config_frame, width=50, show='*')
        self.password_entry.grid(row=1, column=1, pady=5, padx=5)
        
        # Telegram Token
        tk.Label(config_frame, text="Telegram Bot Token:", bg='#2d2d2d', fg='white').grid(row=2, column=0, sticky='w', pady=5, padx=5)
        self.telegram_token_entry = tk.Entry(config_frame, width=50)
        self.telegram_token_entry.grid(row=2, column=1, pady=5, padx=5)
        
        # Telegram Chat ID
        tk.Label(config_frame, text="Telegram Chat ID:", bg='#2d2d2d', fg='white').grid(row=3, column=0, sticky='w', pady=5, padx=5)
        self.chat_id_entry = tk.Entry(config_frame, width=50)
        self.chat_id_entry.grid(row=3, column=1, pady=5, padx=5)
        
        # Word Limit
        tk.Label(config_frame, text="Word Limit:", bg='#2d2d2d', fg='white').grid(row=4, column=0, sticky='w', pady=5, padx=5)
        self.word_limit_entry = tk.Entry(config_frame, width=50)
        self.word_limit_entry.insert(0, "20000")
        self.word_limit_entry.grid(row=4, column=1, pady=5, padx=5)
        
        # Buttons Frame
        btn_frame = tk.Frame(self.root, bg='#1e1e1e')
        btn_frame.pack(pady=20)
        
        self.start_btn = tk.Button(btn_frame, text="▶️ Start Bot", command=self.start_bot, 
                                  bg='#00ff88', fg='black', font=("Helvetica", 12, "bold"),
                                  width=15, height=2)
        self.start_btn.pack(side='left', padx=10)
        
        self.stop_btn = tk.Button(btn_frame, text="️ Stop Bot", command=self.stop_bot,
                                 bg='#ff4444', fg='white', font=("Helvetica", 12, "bold"),
                                 width=15, height=2, state='disabled')
        self.stop_btn.pack(side='left', padx=10)
        
        self.switch_btn = tk.Button(btn_frame, text="🔄 Switch Mode", command=self.switch_mode,
                                   bg='#4444ff', fg='white', font=("Helvetica", 10),
                                   width=15, height=2)
        self.switch_btn.pack(side='left', padx=10)
        
        # Status Label
        self.status_label = tk.Label(self.root, text="Status: Stopped", 
                                    font=("Helvetica", 12), bg='#1e1e1e', fg='#ffaa00')
        self.status_label.pack(pady=10)
        
        # Log Area
        log_frame = tk.Frame(self.root, bg='#2d2d2d')
        log_frame.pack(pady=10, padx=20, fill='both', expand=True)
        
        self.log_text = scrolledtext.ScrolledText(log_frame, height=10, 
                                                 bg='#1e1e1e', fg='#00ff88', 
                                                 font=("Consolas", 9))
        self.log_text.pack(fill='both', expand=True, padx=5, pady=5)
        
    def load_config(self):
        """Load saved config from .env if exists"""
        env_file = Path('.env')
        if env_file.exists():
            try:
                content = env_file.read_text()
                for line in content.split('\n'):
                    if '=' in line and not line.startswith('#'):
                        key, value = line.split('=', 1)
                        if key == 'BOT_USERNAME':
                            self.email_entry.insert(0, value)
                        elif key == 'BOT_PASSWORD':
                            self.password_entry.insert(0, value)
                        elif key == 'TELEGRAM_BOT_TOKEN':
                            self.telegram_token_entry.insert(0, value)
                        elif key == 'TELEGRAM_CHAT_ID':
                            self.chat_id_entry.insert(0, value)
            except Exception as e:
                self.log(f"Error loading config: {e}")
    
    def save_config(self):
        """Update the fields this window owns. Leave API keys already in .env alone."""
        updates = {
            "BOT_USERNAME": self.email_entry.get(),
            "BOT_PASSWORD": self.password_entry.get(),
            "TELEGRAM_BOT_TOKEN": self.telegram_token_entry.get(),
            "TELEGRAM_CHAT_ID": self.chat_id_entry.get(),
            "WORD_LIMIT": self.word_limit_entry.get(),
        }
        env_file = Path(".env")
        lines = env_file.read_text(encoding="utf-8").splitlines() if env_file.exists() else []
        seen = set()
        rewritten = []
        for line in lines:
            if "=" in line and not line.strip().startswith("#"):
                key = line.split("=", 1)[0].strip()
                if key in updates:
                    rewritten.append(f"{key}={updates[key]}")
                    seen.add(key)
                    continue
            rewritten.append(line)
        for key, value in updates.items():
            if key not in seen:
                rewritten.append(f"{key}={value}")
        env_file.write_text("\n".join(rewritten) + "\n", encoding="utf-8")
    
    def log(self, message):
        """Add message to log area"""
        self.log_text.insert('end', message + '\n')
        self.log_text.see('end')
    
    def start_bot(self):
        """Start the bot in a separate thread"""
        if self.is_running:
            messagebox.showwarning("Warning", "Bot is already running!")
            return
        
        # Validate inputs
        if not self.email_entry.get() or not self.password_entry.get():
            messagebox.showerror("Error", "Please enter ATMS email and password!")
            return
        
        # Save config
        self.save_config()
        
        self.is_running = True
        self.start_btn.config(state='disabled')
        self.stop_btn.config(state='normal')
        self.status_label.config(text="Status: Running ", fg='#00ff88')
        self.log("🚀 Starting ATMS Autopilot...")
        
        # Start bot in separate thread
        thread = threading.Thread(target=self.run_bot, daemon=True)
        thread.start()
    
    def run_bot(self):
        """Run the bot process"""
        try:
            # Get the directory where the executable or script is located
            if getattr(sys, 'frozen', False):
                # Running as compiled executable
                application_path = os.path.dirname(sys.executable)
                cmd = [sys.executable, '-m', 'bot.main']
            else:
                # Running as script
                application_path = os.path.dirname(os.path.abspath(__file__))
                cmd = ['python', '-m', 'bot.main']
            
            self.log(f"📂 Working directory: {application_path}")
            self.log(f"🚀 Launching bot process...")
            
            # Launch the bot with the correct working directory
            self.bot_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                universal_newlines=True,
                cwd=application_path  # Ensure bot runs from correct directory
            )
            
            # Read output in real-time
            if self.bot_process.stdout:
                for line in iter(self.bot_process.stdout.readline, ''):
                    if line and line.strip():
                        self.root.after(0, self.log, line.strip())
            
            self.bot_process.wait()
            
        except Exception as e:
            self.root.after(0, self.log, f" Error: {str(e)}")
            import traceback
            self.root.after(0, self.log, traceback.format_exc())
        finally:
            self.root.after(0, self.bot_stopped)
    
    def bot_stopped(self):
        """Called when bot process ends"""
        self.is_running = False
        self.start_btn.config(state='normal')
        self.stop_btn.config(state='disabled')
        self.status_label.config(text="Status: Stopped ", fg='#ff4444')
        self.log("Bot stopped.")
    
    def stop_bot(self):
        """Stop the bot process"""
        if self.bot_process:
            self.bot_process.terminate()
            self.log("️ Stopping bot...")
    
    def switch_mode(self):
        """Switch between claiming and processing modes"""
        try:
            mode_file = Path('logs/bot_mode.json')
            if mode_file.exists():
                data = json.loads(mode_file.read_text())
                current = data.get('mode', 'claiming')
                new_mode = 'processing' if current == 'claiming' else 'claiming'
            else:
                new_mode = 'processing'
            
            mode_file.parent.mkdir(parents=True, exist_ok=True)
            mode_file.write_text(json.dumps({'mode': new_mode}))
            
            self.log(f"Mode switched to: {new_mode.upper()}")
            messagebox.showinfo("Mode Switched", f"Bot will now switch to {new_mode.upper()} mode on next cycle.")
            
        except Exception as e:
            messagebox.showerror("Error", f"Failed to switch mode: {e}")

if __name__ == "__main__":
    root = tk.Tk()
    app = BotController(root)
    root.mainloop()