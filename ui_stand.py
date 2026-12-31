from pathlib import Path
import subprocess, platform, datetime, collections
import sys, os, time, json, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
d=Path(__file__).resolve().parent
if not __debug__ or os.environ.get('HELENE_NATIVE_QA')!='disposable':
    raise SystemExit('Requires a disposable CI runner')
replacement=sys.argv[2:3]==['replacement']
root=d/('replacement' if replacement else 'Helene 4.0.2')
profile=Path.home().resolve()/'Helene'
state=profile/'desktop'
cfgpath=state/'helene.json'
primary=profile/'data'
assert state.is_dir() and state.resolve()==state and not os.path.lexists(profile.parent/'.praxis-desktop')
out=d/'evidence';out.mkdir(exist_ok=True)
exe=root/('runtime/python.exe' if os.name=='nt' else 'runtime/bin/python3')
assert Path(sys.executable).resolve()==exe.resolve()
assert platform.machine().lower() in {'windows':{'amd64','x86_64'},'mac-arm':{'arm64'},'mac-intel':{'x86_64'},'debian':{'x86_64'},'fedora':{'x86_64'}}[sys.argv[1]]
sys.path[:0]=[str(root/'app'),str(root/'app/localharness')]
import psutil
from localharness import agents, carry_payload, desktop_layout, first_start, program_state, session_host, server_return as back
from localharness.windows_paths import logical
assert desktop_layout.portable(root) and desktop_layout.state(root).resolve()==state
def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding='utf8')
main_called=threading.Event()
entered=threading.Event()
release=threading.Event()
class Provider(BaseHTTPRequestHandler):
    def log_message(self,*_):pass
    def do_POST(self):
        req=json.loads(self.rfile.read(int(self.headers['content-length'])))
        if req.get('model')=='qa-main':main_called.set()
        if req.get('model')=='qa-peer':
            entered.set()
            if not release.wait(530):
                self.send_error(503);return
        reply={'id':'qa','object':'chat.completion','model':req.get('model'),'choices':[{'index':0,'message':{'role':'assistant','content':'Hello from the local test.'},'finish_reason':'stop'}]}
        if req.get('stream'):
            chunks=[{'id':'qa','object':'chat.completion.chunk','choices':[{'index':0,'delta':delta,'finish_reason':reason}]} for delta,reason in [({'role':'assistant','content':'Hello from the local test.'},None),({},'stop')]]
            body=(''.join('data: '+json.dumps(c)+'\n\n' for c in chunks)+'data: [DONE]\n\n').encode();mime='text/event-stream'
        else:body=json.dumps(reply).encode();mime='application/json'
        self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)

def wait(fn,timeout=180):
    until=time.monotonic()+timeout
    last=''
    while time.monotonic()<until:
        try:
            value=fn()
            if value:return value
        except (OSError,ValueError,RuntimeError) as err:last=type(err).__name__
        time.sleep(.25)
    raise RuntimeError('Condition did not converge: '+last)

def manifests(tree):
    return {p.parent.name:json.loads(p.read_bytes()) for p in (tree/'memory/runs').glob('*/*/manifest.json')}

def peer_epoch(peer):
    state=peer.tree/'memory/.state'
    assert (state/'forks.mode').read_bytes()==b'active\n'
    database=(state/'forks2.sqlite3').stat()
    assert database.st_size>0 and database.st_ino
    epoch=(state/'forks.epoch').read_text('ascii').strip()
    assert epoch and (state/'epoch'/('sql-'+epoch)).is_dir()
    return dict(epoch=epoch,device=database.st_dev,file=database.st_ino)

def complete(tree, expected=None):
    born=tree/'memory/.state/born.json'
    if not born.is_file():return False
    birth=json.loads(born.read_bytes())
    if birth.get('state')!='done':return False
    rows=manifests(tree)
    assert len(rows)==1 and birth['tries']==1
    rid,row=next(iter(rows.items()))
    assert not expected or rid==expected
    if row.get('status')!='done':return False
    events,=(tree/'memory/runs').glob('*/'+rid+'/events.jsonl')
    kinds=collections.Counter(json.loads(line).get('kind') for line in events.read_bytes().splitlines() if line.strip())
    assert kinds['model_completed']>0 and kinds['model_failed']==0
    return rid

def selected_process(pid, script):
    process=psutil.Process(pid)
    assert Path(logical(process.exe())).resolve(strict=True).is_relative_to(root/'runtime')
    arguments=[Path(logical(arg)) for arg in process.cmdline()]
    assert any(arg.is_absolute() and arg.resolve()==root/'app'/script for arg in arguments)

def selected_profiles(owner):
    descriptor=owner.descriptor
    assert Path(descriptor['program']).resolve()==root and session_host.process_state(descriptor)=='alive'
    selected_process(descriptor['pid'],'localharness/session_host.py')
    assert Path(json.loads((state/'portable-program.json').read_bytes())['program']).resolve()==root
    assert set(a.id for a in agents.roster(root))=={'main','peer'}
    profiles={}
    for agent_id,path in [('main',cfgpath),('peer',state/'agents/peer/helene.json')]:
        agent=agents.find(root,agent_id)
        assert agent.config.resolve()==path and agent.tree.resolve().is_relative_to(profile)
        cfg=agents.read_config(path)
        for key,dest in [('code',root/'tree'),('python',exe),('runner',root/'app/localharness/runner.py'),('app',root/'app/deskapp.py')]:
            assert Path(cfg[key]).is_absolute() and Path(cfg[key]).resolve(strict=True)==dest
        proof=owner.readiness(timeout=90,agent=agent,require_runner=True)
        assert proof['id']==agent_id and Path(proof['tree'])==agent.tree.resolve() and Path(proof['code'])==root/'tree'
        selected_process(proof['channel_pid'],'deskapp.py')
        selected_process(proof['runner_pid'],'localharness/runner.py')
        identity=json.loads((agent.tree/'memory/.control/profile-identity.json').read_bytes())['id']
        profiles[agent_id]=dict(tree=str(agent.tree.resolve()),identity=identity)
    assert len({p['identity'] for p in profiles.values()})==2
    returned=Path(profiles['main']['tree'])
    assert returned.is_relative_to(state/'returns') and (returned/'memory/server-only.txt').read_text()=='Remote memory'
    code=json.loads((returned/'memory/.state/server-transfer.json').read_bytes())['returned']['code']
    review=Path(code['review_copy']['code']).resolve(strict=True)
    assert code['private'] and review.is_relative_to(state/'returns') and (review/'qa_server_only.py').is_file()
    assert not (root/'tree/qa_server_only.py').exists()
    return profiles

def reopen(entry):
    # Do not call session_host.attach: it could launch a missing owner and
    # cover up a broken native entry. Observe the actual GUI's descriptor.
    snapshot=json.loads((d/'before-replacement.json').read_bytes())
    def stage(step):dump(out/'seed.json',dict(step='reopen-'+step))
    def live_window():
        descriptor=session_host.read(session_host.control_path(root))
        if descriptor.get('state')!='running' or session_host.process_state(descriptor)!='alive':return
        assert descriptor['generation']!=snapshot['generation'] and Path(descriptor['program']).resolve()==root
        for view in descriptor.get('observers',[]):
            if not view['origin'] or session_host.process_state(view)!='alive':continue
            path=program_state.window_control(root,view['pid'])
            assert path.resolve().is_relative_to(state)
            control=json.loads(path.read_bytes())
            if not control['ui_ready']:continue
            assert control['pid']==view['pid'] and control['origin']==view['origin'] and Path(control['root']).resolve()==root
            if sys.platform=='darwin':
                assert Path(psutil.Process(view['pid']).exe()).resolve()==entry
            else:
                selected_process(view['pid'],'windows_start.py' if os.name=='nt' else 'python_app.py')
            return descriptor,view
    stage('launcher')
    launcher=subprocess.Popen([entry],cwd=root,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    descriptor,view=wait(live_window,300)
    owner=session_host.SessionClient(root,descriptor,lambda *args:None)
    try:
        stage('profiles')
        assert selected_profiles(owner)==snapshot['profiles']
        peer=agents.find(root,'peer')
        stage('sql')
        assert peer_epoch(peer)==snapshot['epoch']
        assert complete(peer.tree,snapshot['peer_run']) and complete(agents.find(root,'main').tree,snapshot['main_run'])
        stage('close')
        from localharness.migration_windows import request_python_exit
        request_python_exit(root,view['pid'],observer_only=True)
        wait(lambda:session_host.process_state(view) in ('absent','changed'),60)
        assert launcher.wait(timeout=45)==0
    finally:
        owner.shutdown(owner_exit=True)
    wait(lambda:session_host.process_state(descriptor) in ('absent','changed'),60)

if replacement:
    reopen(root/sys.argv[3])
    raise SystemExit(0)

def profile_status():
    # Smoke the shipped helper before creating either agent. Console fallback
    # and readiness on stdout are not proof that a desktop user saw a window.
    from localharness import desktop_status
    if sys.platform=='darwin':
        import Quartz
    def visible():
        children=psutil.Process().children()
        # WebView may spawn its own renderer/network helpers below this presenter.
        assert len(children)==1
        child=children[0]
        selected_process(child.pid,'localharness/desktop_status.py')
        if sys.platform=='darwin':
            windows=Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly,Quartz.kCGNullWindowID)
            for window in windows:
                # macOS can redact other processes' titles without Screen Recording.
                if window.get('kCGWindowOwnerPID')!=child.pid or window.get('kCGWindowLayer')!=0:continue
                bounds=window['kCGWindowBounds']
                if 430<=bounds['Width']<=580 and 290<=bounds['Height']<=460 and window['kCGWindowAlpha']>0:
                    return child,['screencapture','-x','-l',str(window['kCGWindowNumber'])], ','.join(str(int(bounds[k])) for k in ('X','Y','Width','Height'))
        else:
            for line in subprocess.check_output(['wmctrl','-lp'],text=True).splitlines():
                fields=line.split(None,4)
                if len(fields)!=5 or fields[2]!=str(child.pid) or fields[4]!='Hélène':continue
                info=subprocess.check_output(['xwininfo','-id',fields[0]],text=True)
                dims={k.strip():v.strip() for line in info.splitlines() if ':' in line for k,v in [line.split(':',1)]}
                if ('Map State: IsViewable' in info and 430<=int(dims['Width'])<=580
                        and 290<=int(dims['Height'])<=460):return child,['import','-window',fields[0]]
    started=time.monotonic()
    desktop_status.begin([])
    records=[time.monotonic()-started]
    try:
        child,capture,rect=wait(visible,45)
        for i,delay in enumerate((0,1,2,4,6,9,12,16,22)):
            time.sleep(max(0,started+delay-time.monotonic()))
            if i==3:desktop_status.checked(root,False)
            if i==5:desktop_status.opening({'needs_local_setup':False},True)
            assert visible()[0].pid==child.pid
            path=out/('frame-%d.png'%i)
            rc=subprocess.run([*capture,str(path)],capture_output=True,timeout=15).returncode
            crop=out/('frame-%d.png'%(i+10))
            assert visible()==(child,capture,rect)
            cr=subprocess.run(['screencapture','-x','-R'+rect,str(crop)],capture_output=True,timeout=15).returncode
            records.append([i,time.monotonic()-started,rc,path.stat().st_size if path.exists() else 0,cr,crop.stat().st_size if crop.exists() else 0])
            dump(out/'result.json',records)
        assert not cfgpath.exists() and not (primary/'memory/.control/desktop-session.json').exists()
    finally:desktop_status.close()
    assert not child.is_running()
profile_status()
