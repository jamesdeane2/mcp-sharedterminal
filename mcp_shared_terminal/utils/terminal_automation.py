"""Terminal automation for macOS - Simplified to just Terminal.app."""

import subprocess
import logging
from typing import Tuple

logger = logging.getLogger(__name__)


def open_terminal_with_tmux(session_name: str) -> Tuple[bool, str]:
    """Open Terminal.app and attach to tmux session.
    
    Args:
        session_name: Name of the tmux session
        
    Returns:
        (success, message)
    """
    # Only works on macOS
    import platform
    if platform.system() != "Darwin":
        return (False, "Terminal automation only works on macOS")
    
    # Simple AppleScript to open Terminal and attach
    applescript = f'''
    tell application "Terminal"
        activate
        tell application "System Events"
            keystroke "t" using command down
        end tell
        delay 0.5
        do script "tmux attach-session -t {session_name}" in selected tab of the front window
    end tell
    '''
    
    try:
        result = subprocess.run(
            ["osascript", "-e", applescript],
            capture_output=True,
            text=True,
            timeout=10
        )
        
        if result.returncode == 0:
            return (True, f"Opened Terminal and attached to '{session_name}'")
        else:
            return (False, f"Failed to open Terminal: {result.stderr}")
            
    except subprocess.TimeoutExpired:
        return (False, "Terminal opening timed out")
    except Exception as e:
        return (False, f"Error: {str(e)}")
