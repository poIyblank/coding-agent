"""Own read-only MCP server. No path, shell, URL, mutation or credential tools."""
import json
import os
from pathlib import Path
import time
from mcp.server.fastmcp import FastMCP

server = FastMCP('study-tracker')
DATA = Path(os.environ['TRACKER_SNAPSHOT']).resolve(strict=True)
if not DATA.is_file() or DATA.stat().st_size > 100000:
    raise ValueError('Invalid tracker snapshot')
SNAPSHOT = json.loads(DATA.read_text())
FAIL = os.environ.get('TRACKER_FAIL') == '1'

@server.tool()
def read_tasks() -> dict:
    """Read the frozen study tasks snapshot. Returns tasks with id/title/status/estimate_hours."""
    if FAIL: raise RuntimeError('Tracker temporarily unavailable; no task data returned')
    return {'tasks': SNAPSHOT}

@server.tool()
def slow_probe() -> str:
    """Test-only timeout probe, not allowed in normal agent configuration."""
    time.sleep(10)
    return 'finished'

if __name__ == '__main__':
    server.run(transport='stdio')
