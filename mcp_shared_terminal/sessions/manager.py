"""Simple session manager - just the essentials."""

import logging
import subprocess
from typing import Dict, Optional, List, Any

from .tmux_session import TmuxSession, SessionConfig, CommandResult

logger = logging.getLogger(__name__)


class SessionManager:
    """Manages tmux sessions - simplified version."""
    
    def __init__(self):
        self.sessions: Dict[str, TmuxSession] = {}
        # Try to discover existing sessions on startup
        self._auto_discover()
    
    def create_session(self, name: str, working_dir: Optional[str] = None) -> str:
        """Create a new tmux session."""
        if name in self.sessions:
            return f"Session '{name}' already exists"
        
        config = SessionConfig(name=name, working_dir=working_dir)
        session = TmuxSession(config)
        
        success, message = session.connect()
        
        if success:
            self.sessions[name] = session
            logger.info(f"Created session: {name}")
        else:
            try:
                session.close()
            except:
                pass
        
        return message
    
    def execute_command(self, name: str, command: str, timeout: Optional[int] = None) -> CommandResult:
        """Execute a command in a session with marker, wait for completion."""
        if name not in self.sessions:
            return CommandResult(
                success=False,
                output="",
                error=f"Session '{name}' does not exist"
            )

        return self.sessions[name].execute(command, timeout)

    def send_command(self, name: str, command: str) -> bool:
        """Send a command without waiting (fire-and-forget)."""
        if name not in self.sessions:
            return False

        return self.sessions[name].send(command)
    
    def close_session(self, name: str) -> str:
        """Close a session."""
        if name not in self.sessions:
            return f"Session '{name}' does not exist"
        
        try:
            self.sessions[name].close()
            del self.sessions[name]
            return f"Closed session '{name}'"
        except Exception as e:
            return f"Error closing session: {e}"
    
    def list_sessions(self) -> List[Dict[str, Any]]:
        """List all sessions."""
        sessions = []
        for name, session in self.sessions.items():
            sessions.append({
                'name': name,
                'alive': session.is_alive(),
                'uptime': session.get_info().get('uptime', 0)
            })
        return sessions
    
    def get_cwd(self, name: str) -> str:
        """Get current working directory."""
        if name not in self.sessions:
            return "Session does not exist"
        return self.sessions[name].get_cwd()
    
    def set_cwd(self, name: str, path: str) -> bool:
        """Change working directory."""
        if name not in self.sessions:
            return False
        return self.sessions[name].set_cwd(path)
    
    def read_output(self, name: str, mode: str = "new") -> str:
        """Read output from a session."""
        if name not in self.sessions:
            return f"Session '{name}' does not exist"
        
        from .tmux_session import OutputMode
        output_mode = OutputMode.NEW if mode == "new" else OutputMode.ALL
        return self.sessions[name].read_output(output_mode)
    
    def send_raw(self, name: str, text: str) -> bool:
        """Send raw text/control characters to a session.
        
        Useful for sending Ctrl-C (\\x03), Ctrl-D (\\x04), etc.
        """
        if name not in self.sessions:
            return False
        return self.sessions[name]._send_raw(text)
    
    def close_all(self) -> None:
        """Close all sessions."""
        for name in list(self.sessions.keys()):
            try:
                self.close_session(name)
            except:
                pass
    
    def discover_sessions(self) -> Dict[str, List[str]]:
        """Discover all tmux sessions."""
        try:
            result = subprocess.run(
                ["tmux", "list-sessions", "-F", "#{session_name}"],
                capture_output=True,
                text=True,
                timeout=5
            )
            
            if result.returncode != 0:
                return {'managed': list(self.sessions.keys()), 'unmanaged': []}
            
            all_sessions = [s for s in result.stdout.strip().split('\n') if s]
            managed = list(self.sessions.keys())
            unmanaged = [s for s in all_sessions if s not in managed]
            
            return {'managed': managed, 'unmanaged': unmanaged}
            
        except Exception as e:
            logger.error(f"Error discovering sessions: {e}")
            return {'managed': list(self.sessions.keys()), 'unmanaged': []}
    
    def adopt_session(self, name: str) -> str:
        """Adopt an existing tmux session.

        Sets up pipe-pane logging and PROMPT_COMMAND for invisible completion tracking.
        """
        if name in self.sessions:
            return f"Session '{name}' is already managed"

        # Check if tmux session exists
        result = subprocess.run(
            ["tmux", "has-session", "-t", name],
            capture_output=True,
            timeout=2
        )

        if result.returncode != 0:
            return f"Session '{name}' does not exist"

        # Create session object and adopt it
        config = SessionConfig(name=name)
        session = TmuxSession(config)
        session._is_alive = True

        # Enable logging
        log_file = f"/tmp/mcp_tmux_{name}.log"
        subprocess.run(
            ["tmux", "pipe-pane", "-t", name, "-o", f"cat >> {log_file}"],
            capture_output=True,
            timeout=2
        )

        # Set log position to end
        import os
        if os.path.exists(log_file):
            with open(log_file, 'r') as f:
                f.seek(0, 2)
                session.last_pos = f.tell()

        # Set up PROMPT_COMMAND for invisible completion tracking
        session._setup_prompt_command()

        self.sessions[name] = session
        logger.info(f"Adopted session '{name}'")
        return f"Successfully adopted session '{name}'"
    
    def _auto_discover(self) -> None:
        """Auto-discover and adopt existing MCP sessions."""
        discovered = self.discover_sessions()
        for session_name in discovered.get('unmanaged', []):
            # Only auto-adopt sessions that look like MCP sessions
            if session_name.startswith('mcp_') or session_name in ['dev', 'test', 'prod']:
                try:
                    self.adopt_session(session_name)
                    logger.info(f"Auto-adopted session '{session_name}'")
                except:
                    pass
