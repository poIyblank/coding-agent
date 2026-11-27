"""Real MCP SDK transport. Only explicitly configured stdio programs/tools run."""
import asyncio
from datetime import timedelta
import json
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .common import ROOT

def sandbox_command(command,args,config,env):
    if sys.platform!='darwin':
        if not config.get('trusted_server',False):
            raise ValueError('Non-macOS requires an explicitly trusted server or external isolation wrapper')
        return command,args
    # Sandbox inherited by every child. No network, no home contents, no writes.
    paths=['/System','/usr','/Library/Frameworks/Python.framework',str(ROOT/'.venv')]
    paths += config.get('read_paths',[])
    literals=['/dev/null','/dev/urandom',command]
    literals += [x for x in args if Path(x).is_absolute() and Path(x).is_file()]
    if env.get('TRACKER_SNAPSHOT'):literals.append(env['TRACKER_SNAPSHOT'])
    profile='(version 1)(allow default)(deny network*)'
    exclusions=''.join('(require-not (subpath '+json.dumps(x)+'))' for x in paths)
    exclusions+=''.join('(require-not (literal '+json.dumps(x)+'))' for x in literals)
    profile+='(deny file-read-data (require-all (require-any (subpath "/Users") (subpath "/private/tmp") (subpath "/private/var/folders"))'+exclusions+'))'
    profile+='(deny file-write* (require-not (literal "/dev/null")))'
    return '/usr/bin/sandbox-exec',['-p',profile,command,*args]

async def exchange(config, operation, arguments=None):
    command = sys.executable if config['command'] == '{python}' else config['command']
    args = [str(ROOT / x[7:]) if x.startswith('{root}/') else x for x in config.get('args', [])]
    env = {'PATH': '/usr/bin:/bin', 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONNOUSERSITE': '1'}
    env.update(config.get('env', {}))
    command,args=sandbox_command(command,args,config,env)
    timeout = float(config.get('timeout', 8))
    if not 0 < timeout <= 60: raise ValueError('MCP timeout must be 0..60 seconds')
    # stderr is bounded by OS disposal; never mix server output with protocol or expose secrets.
    with open(os.devnull, 'w') as errlog:
        params = StdioServerParameters(command=command, args=args, env=env, cwd=config.get('cwd', str(ROOT)))
        async with stdio_client(params, errlog=errlog) as (reader, writer):
            async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=timeout)) as session:
                await session.initialize()
                if operation == 'list':
                    result = await session.list_tools()
                    return [t.model_dump(mode='json') for t in result.tools]
                result = await session.call_tool(operation, arguments or {},
                                                 read_timeout_seconds=timedelta(seconds=timeout))
                return result.model_dump(mode='json')

def request(config, operation, arguments=None):
    async def bounded():
        return await asyncio.wait_for(exchange(config, operation, arguments), timeout=config.get('timeout', 8)+5)
    return asyncio.run(bounded())

def configured_tools(servers, events):
    result = {}
    for server, config in servers.items():
        if not config.get('enabled', True): continue
        try:
            tools = request(config, 'list')
            for tool in tools:
                if tool['name'] in config.get('tools', {}):
                    name = 'mcp__'+server+'__'+tool['name']
                    result[name] = dict(server=server, tool=tool['name'], description=tool.get('description',''),
                                        schema=tool['inputSchema'], rule=config['tools'][tool['name']])
            events.emit('mcp_connected', server=server, tools=[t['name'] for t in tools])
        except Exception as exc:
            events.emit('mcp_error', server=server, error=type(exc).__name__, operation='initialize')
    return result
