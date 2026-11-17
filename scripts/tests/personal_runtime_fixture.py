#!/usr/bin/env python3
"""Loopback-only fault/tool fixture. Not an AI model. No external requests."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import argparse, json, socket, time, uuid

class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self,*args): pass
    def reply(self,value,status=200):
        data=json.dumps(value,ensure_ascii=False).encode();self.send_response(status)
        self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    def do_GET(self):
        if self.path.endswith('/models'):self.reply({'data':[{'id':'gpt-4.1','object':'model'}]})
        elif self.path=='/health':self.reply({'fixture':True,'external_requests':False})
        else:self.reply({'error':{'message':'fixture route missing'}},404)
    def mcp_fixture(self, body):
        method = body.get('method')
        if method == 'notifications/initialized':
            self.send_response(202)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        results = {
            'initialize': {
                'protocolVersion': '2025-06-18',
                'capabilities': {'tools': {}},
                'serverInfo': {'name': 'Personal selection fixture', 'version': '1'},
            },
            'tools/list': {'tools': [{
                'name': 'echo_fixture', 'description': 'Returns fixed test text',
                'inputSchema': {'type': 'object', 'properties': {}},
            }]},
            'tools/call': {'content': [{'type': 'text', 'text': 'personal-mcp-fixture-ok'}]},
        }
        self.reply({'jsonrpc': '2.0', 'id': body.get('id'), 'result': results.get(method, {})})

    def do_POST(self):
        n=int(self.headers.get('Content-Length','0'))
        if n>4*1024**2:self.reply({'error':{'message':'fixture input too large'}},413);return
        body=json.loads(self.rfile.read(n))
        if self.path=='/mcp':
            self.mcp_fixture(body)
            return
        messages=body.get('messages',[])
        user=next((m for m in reversed(messages) if m.get('role')=='user'),{})
        content=user.get('content','');text=content if isinstance(content,str) else json.dumps(content)
        if 'fixture-drop' in text:
            self.close_connection=True
            try:self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:pass
            return
        if 'fixture-503' in text:self.reply({'error':{'message':'Intentional local fixture failure'}},503);return
        last_tool=messages[-1].get('role')=='tool' if messages else False
        finish='stop';message={'role':'assistant','content':'本地测试接口已完成；这不是模型生成结果。'}
        if not last_tool and ('verifytools' in text or 'fixture-settings' in text):
            command="printf 'sandbox-tool-ok\\n'"
            if 'fixture-settings' in text:
                command="HOME=/root sh /root/.ictrl/bin/ictrl.sh call launch_app '{\"bundle_id\":\"com.apple.Preferences\"}' && HOME=/root sh /root/.ictrl/bin/ictrl.sh call page_source '{\"visible_only\":true,\"max_children\":25}'"
            finish='tool_calls';message={'role':'assistant','content':None,'tool_calls':[{'id':'fixture_'+uuid.uuid4().hex[:10],'type':'function','function':{'name':'shell_execute','arguments':json.dumps({'tool_title':'本地受限验证','command':command,'timeout':30})}}]}
        tool = None
        if not last_tool and 'personal-fixture-memory' in text:
            tool = ('memory_write', {'tool_title': 'Write synthetic memory', 'content': 'personal-memory-fixture-ok'})
        elif not last_tool and 'personal-fixture-parent' in text:
            tool = ('subagent_task', {'tool_title': 'Run local child fixture', 'action': 'delegate',
                                      'task': 'Respond with one synthetic test message.', 'wait': True})
        elif not last_tool and 'personal-fixture-mcp' in text:
            tool = ('shell_execute', {'tool_title': 'Call local fixture server',
                                      'command': 'minis-mcp-cli call personal-selection-qa echo_fixture', 'timeout': 30})
        if tool is not None:
            name, arguments = tool
            finish = 'tool_calls'
            message = {'role': 'assistant', 'content': None, 'tool_calls': [{
                'id': 'fixture_'+uuid.uuid4().hex[:10], 'type': 'function',
                'function': {'name': name, 'arguments': json.dumps(arguments)},
            }]}
        common={'id':'fixture_'+uuid.uuid4().hex,'created':int(time.time()),'model':body.get('model','gpt-4.1')}
        if not body.get('stream'):
            self.reply({**common,'object':'chat.completion','choices':[{'index':0,'message':message,'finish_reason':finish}],'usage':{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2}});return
        self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Connection','close');self.end_headers()
        delta=dict(message)
        if 'tool_calls' in delta:delta['tool_calls']=[{'index':0,**delta['tool_calls'][0]}]
        chunks=[{**common,'object':'chat.completion.chunk','choices':[{'index':0,'delta':delta,'finish_reason':None}]},{**common,'object':'chat.completion.chunk','choices':[{'index':0,'delta':{},'finish_reason':finish}]}]
        try:
            for index,chunk in enumerate(chunks):
                self.wfile.write(('data: '+json.dumps(chunk,ensure_ascii=False)+'\n\n').encode());self.wfile.flush()
                if index==0 and 'fixture-slow' in text:time.sleep(20)
            self.wfile.write(b'data: [DONE]\n\n');self.wfile.flush()
        except (BrokenPipeError,ConnectionResetError,OSError):pass
        self.close_connection=True
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=51868);a=p.parse_args()
    server=ThreadingHTTPServer(('127.0.0.1',a.port),Handler)
    print(json.dumps({'fixture':True,'port':server.server_port,'external_requests':False}),flush=True)
    server.serve_forever()
