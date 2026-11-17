#!/usr/bin/env python3
"""Exercise the selected profile with harmless local fixtures on the dedicated simulator."""
import json
import sys

import personal_followup_runtime as runtime

b = runtime.b
OUT = b.WORK / 'personal-feature-selection-results.json'
MCP_NAME = 'personal-selection-qa'


def get_tool_results(session_id):
    messages = b.rpc('chat.messages.list', {'sessionId': session_id, 'limit': 30})['messages']
    return [tool for message in messages for tool in message.get('toolCalls', []) if 'result' in tool]


def verify_turn(entry_id, report, prompt, expected):
    session_id = b.send(prompt, entry_id)['sessionId']
    report['sessions'].append(session_id)
    runtime.save(report)
    b.settle(session_id, seconds=30)
    results = get_tool_results(session_id)
    return any(tool.get('success') is True and expected in tool['result'] for tool in results)


def main():
    report = json.loads(runtime.REPORT.read_text())
    checks = {}
    try:
        types = b.rpc('provider.types')['types']
        checks['api_key_only_provider_list'] = bool(types) and all(
            item['supportedCredentials'] in (['apiKey'], []) for item in types
        )
        try:
            b.rpc('provider.instances.create', {
                'providerType': 'openAI', 'label': 'synthetic OAuth rejected', 'credentialType': 'oauth',
            })
            checks['oauth_rejected'] = False
        except b.RPCError as err:
            checks['oauth_rejected'] = err.code == -32602

        checks['automatic_memory_write'] = verify_turn(
            report['entryId'], report, 'personal-fixture-memory', 'Memory saved to'
        )
        checks['subagent_runs_and_returns'] = verify_turn(
            report['entryId'], report, 'personal-fixture-parent', '本地测试接口已完成'
        )

        b.rpc('debug.mcp.import', {'json': json.dumps({'mcpServers': {
            MCP_NAME: {'url': 'http://127.0.0.1:51868/mcp'},
        }})})
        try:
            result = b.rpc('debug.shellExecute', {
                'command': f'minis-mcp-cli call {MCP_NAME} echo_fixture',
                'stdinScript': True, 'timeout': 48,
            }, timeout=55)
            checks['mcp_local_endpoint_call'] = (
                result.get('exitCode') == 0 and 'personal-mcp-fixture-ok' in result.get('stdout', '')
            )
        finally:
            b.rpc('debug.mcp.delete', {'id': MCP_NAME})
        result = b.rpc('debug.shellExecute', {
            'command': 'apple-bluetooth --help',
            'stdinScript': True, 'timeout': 8,
        }, timeout=12)
        checks['bluetooth_tool_available'] = result.get('exitCode') == 0
        for tool in ('minis-scheduled', 'apple-alarm', 'apple-clipboard', 'apple-location', 'apple-photos'):
            result = b.rpc('debug.shellExecute', {
                'command': tool + ' --help', 'stdinScript': True, 'timeout': 8,
            }, timeout=12)
            checks[tool + '_disabled'] = result.get('exitCode') == 4
    finally:
        OUT.write_text(json.dumps(checks, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps(checks, ensure_ascii=False))
    return 0 if checks and all(checks.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
