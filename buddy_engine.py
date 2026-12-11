"""Small, explicit provider adapter for Buddy V8. No network in offline mode."""
import json
import os
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def is_external_tool(name):
    return name not in {'note.create','note.append','todo.add','todo.list','timer.start','calc.eval','dice.roll','rps.play','trivia','trivia.check','guess'}

def request_spec(config, prompt, history):
    mode = config.get('provider','offline')
    if mode == 'offline':
        raise ValueError('Offline mode does not make model requests')
    limit = max(1, min(32, int(config.get('max_context_turns',12))))
    messages = [{'role':'system','content':prompt}]
    messages += [{'role':'user' if who=='You' else 'assistant','content':str(text)} for who,text in history[-limit:] if who in ('You','Buddy')]
    if mode == 'ollama':
        model = config.get('ollama_model','').strip()
        if not model: raise ValueError('Select an installed Ollama model')
        return 'http://127.0.0.1:11434/api/chat', {'model':model,'messages':messages,'stream':False}, {}
    if mode == 'openai':
        key = os.environ.get('OPENAI_API_KEY')
        if not key: raise ValueError('OPENAI_API_KEY is not set')
        return 'https://api.openai.com/v1/chat/completions', {'model':config.get('model','gpt-4o-mini'),'messages':messages,'temperature':float(config.get('temperature',0.6))}, {'Authorization':'Bearer '+key}
    raise ValueError('Unsupported provider')

def reply(config,prompt,history):
    url, payload, headers = request_spec(config,prompt,history)
    req = Request(url, data=json.dumps(payload).encode(), headers={'Content-Type':'application/json',**headers}, method='POST')
    handlers = [NoRedirect()]
    if config.get('provider') == 'ollama': handlers.append(ProxyHandler({}))
    with build_opener(*handlers).open(req,timeout=30) as response:
        result=json.loads(response.read(2_000_000))
    if config.get('provider')=='ollama': return result['message']['content'].strip()
    return result['choices'][0]['message']['content'].strip()
