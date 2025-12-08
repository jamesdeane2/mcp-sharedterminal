"""Session helper utilities for pre-flight checks and command classification."""

import subprocess
import logging
from functools import wraps
from typing import Tuple, Callable, Any

logger = logging.getLogger(__name__)

# Shells that indicate "ready for input"
READY_SHELLS = frozenset({"bash", "zsh", "sh", "fish", "dash", "ksh", "tcsh", "csh"})

# Commands that are typically interactive/blocking
INTERACTIVE_COMMANDS = frozenset({
    # Editors
    "vim", "nvim", "vi", "nano", "emacs", "pico", "joe", "micro",
    # Pagers
    "less", "more", "most",
    # REPLs
    "python", "python3", "ipython", "node", "irb", "ruby", "ghci", "lua", "R",
    # Monitoring
    "top", "htop", "btop", "watch", "tail",
    # Network
    "ssh", "telnet", "ftp", "sftp", "nc", "netcat",
    # Shells
    "bash", "zsh", "sh", "fish",
    # Database CLIs
    "mysql", "psql", "sqlite3", "mongo", "redis-cli",
    # Other
    "man", "info", "su", "sudo",
})


def check_session_ready(session_name: str) -> Tuple[bool, str]:
    """Check if a tmux session's shell is at prompt, ready for commands.
    
    Args:
        session_name: Name of the tmux session
        
    Returns:
        (is_ready, current_process) - is_ready is True if shell is at prompt
    """
    try:
        result = subprocess.run(
            ["tmux", "list-panes", "-t", session_name, "-F", "#{pane_current_command}"],
            capture_output=True,
            text=True,
            timeout=2
        )
        
        if result.returncode != 0:
            logger.warning(f"Failed to check session '{session_name}': {result.stderr}")
            # If we can't check, assume ready (fail open)
            return (True, "unknown")
        
        current = result.stdout.strip().split('\n')[0]  # Take first pane
        is_ready = current.lower() in READY_SHELLS
        
        return (is_ready, current)
        
    except subprocess.TimeoutExpired:
        logger.warning(f"Timeout checking session '{session_name}'")
        return (True, "unknown")
    except Exception as e:
        logger.error(f"Error checking session '{session_name}': {e}")
        return (True, "unknown")


def is_interactive_command(command: str) -> Tuple[bool, str]:
    """Check if a command is likely interactive/blocking.
    
    Args:
        command: The command string to check
        
    Returns:
        (is_interactive, base_command) - is_interactive is True if command
        appears to be interactive, base_command is the extracted command name
    """
    # Extract the base command (first word, ignoring env vars and sudo)
    parts = command.strip().split()
    
    if not parts:
        return (False, "")
    
    # Skip past env vars (FOO=bar) and common prefixes
    idx = 0
    while idx < len(parts):
        part = parts[idx]
        if '=' in part and not part.startswith('-'):
            idx += 1
            continue
        if part in ("sudo", "nohup", "time", "nice", "env"):
            idx += 1
            continue
        break
    
    if idx >= len(parts):
        return (False, "")
    
    base_cmd = parts[idx].split('/')[-1]  # Handle full paths like /usr/bin/vim
    
    # Check against known interactive commands
    is_interactive = base_cmd.lower() in INTERACTIVE_COMMANDS
    
    # Special case: tail with -f is interactive, tail without isn't
    if base_cmd == "tail" and "-f" not in command and "--follow" not in command:
        is_interactive = False
    
    # Special case: python/node with a script argument is usually not interactive
    if base_cmd in ("python", "python3", "node", "ruby"):
        # If there's a .py/.js/.rb file argument, probably not interactive
        remaining = parts[idx + 1:] if idx + 1 < len(parts) else []
        for arg in remaining:
            if arg.startswith('-'):
                continue
            if any(arg.endswith(ext) for ext in ('.py', '.js', '.rb', '.lua', '.r', '.R')):
                is_interactive = False
                break
    
    return (is_interactive, base_cmd)


def requires_ready_session(func: Callable) -> Callable:
    """Decorator that checks if session is ready before executing.
    
    Expects the decorated method to be on an object with `session_name` attribute
    and to return a CommandResult-like object.
    
    If session is not ready, returns early with an error.
    """
    @wraps(func)
    def wrapper(self, *args, **kwargs) -> Any:
        # Import here to avoid circular dependency
        from ..sessions.tmux_session import CommandResult
        
        ready, current_process = check_session_ready(self.session_name)
        
        if not ready:
            return CommandResult(
                success=False,
                output="",
                error=f"Session busy: '{current_process}' is running in foreground. "
                      f"Send Ctrl-C (session_interrupt) to stop it, or use session_send for async commands.",
                exit_code=None
            )
        
        return func(self, *args, **kwargs)
    
    return wrapper
