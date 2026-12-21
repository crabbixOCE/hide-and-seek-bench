"""Explicit single policy call. No model calls when verifying or replaying."""
import json,subprocess,os,sys,tempfile
from pathlib import Path

def request(city,model):
    folder=Path(__file__).resolve().parent/city
    path=folder/(model+'.policy')
    if path.exists():
        raise FileExistsError(path)
    prompt=(folder/'prompt.txt').read_text()
    env=os.environ.copy()
    for key in ['ANTHROPIC_API_KEY','ANTHROPIC_BASE_URL','OPENAI_API_KEY','OPENAI_BASE_URL','CODEX_API_KEY','GEMINI_API_KEY','GOOGLE_API_KEY']:
        env.pop(key,None)
    if model=='claude-opus-5-5':
        args=['claude','-p','--no-session-persistence','--tools','','--max-turns','1','--model',model,'--effort','low','--strict-mcp-config',prompt]
    elif model=='gemini-4-neon-low':
        args=['agy','--model',model,'--mode','plan','--disable-slash-commands','--print-timeout','90s','-p',prompt]
    elif model in ['gpt-6.1-terra','gpt-6.2-sol','gpt-6.3-astra']:
        args=['codex','exec','--ephemeral','--ignore-user-config','-s','read-only','-m',model,'-c','model_reasoning_effort="low"','--skip-git-repo-check']
        for tool in ['shell_tool','unified_exec','multi_agent','multi_agent_v2','apps','plugins','browser_use']:
            args.extend(['--disable',tool])
        args.append(prompt)
    else:
        raise ValueError(model)
    with tempfile.TemporaryDirectory() as tmp:
        r=subprocess.run(args,cwd=tmp,env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=130)
    if r.returncode:
        raise RuntimeError(r.stderr[-350:])
    print(model,r.stdout[:200])
    policy=json.loads(r.stdout[r.stdout.index('{'):r.stdout.rindex('}')+1])
    path.write_text(json.dumps(policy)+'\n')

if __name__=='__main__':
    request(*sys.argv[1:])
