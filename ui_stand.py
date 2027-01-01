from pathlib import Path
import subprocess, platform, datetime, collections
import sys, os, time, json, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
d=Path(__file__).resolve().parent
if not __debug__ or os.environ.get('HELENE_NATIVE_QA')!='disposable':
    raise SystemExit('Requires a disposable CI runner')
replacement=sys.argv[2:3]==['replacement']
root=d/('replacement' if replacement else 'Helene 4.0.3')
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
                    return child,['screencapture','-x','-l',str(window['kCGWindowNumber'])]
        else:
            for line in subprocess.check_output(['wmctrl','-lp'],text=True).splitlines():
                fields=line.split(None,4)
                if len(fields)!=5 or fields[2]!=str(child.pid) or fields[4]!='Hélène':continue
                info=subprocess.check_output(['xwininfo','-id',fields[0]],text=True)
                dims={k.strip():v.strip() for line in info.splitlines() if ':' in line for k,v in [line.split(':',1)]}
                if ('Map State: IsViewable' in info and 430<=int(dims['Width'])<=580
                        and 290<=int(dims['Height'])<=460):return child,['import','-window',fields[0]]
    desktop_status.begin([])
    try:
        desktop_status.checked(root,False)
        desktop_status.opening({'needs_local_setup':False},True)
        child,capture=wait(visible,45)
        time.sleep(2)
        assert visible()[0].pid==child.pid
        assert not cfgpath.exists() and not (primary/'memory/.control/desktop-session.json').exists()
        subprocess.run([*capture,str(out/'profile-status.png')],capture_output=True,timeout=15,check=sys.platform!='darwin')
    finally:
        desktop_status.close()
    assert not child.is_running()

if os.name!='nt':
    dump(out/'diagnostics.json',dict(step='pre-core-status',windows=[]))
    profile_status()

server=ThreadingHTTPServer(('127.0.0.1',0),Provider)
threading.Thread(target=server.serve_forever,daemon=True).start()
model=dict(key='fixture',provider_id='compatible',framework='openai',api_mode='chat_completions',base_url=f'http://127.0.0.1:{server.server_port}/v1',model='qa-peer')

assert not cfgpath.exists() and not (primary/'memory').exists()
cfg=dict(mode='remote',base='http://127.0.0.1:9',tree=str(primary),code=str(root/'tree'),port=29781,python=str(exe),app=str(root/'app/deskapp.py'),runner=str(root/'app/localharness/runner.py'),
         agent={'name':'QA main'},owner={'name':'QA','room':'Main'},telegram={},model={**model,'model':'qa-main'},relay={'enabled':False},voice={'enabled':False},phone={'enabled':False},setup_complete=True,read_dotenv=False)
dump(cfgpath,cfg)
assert first_start.receipt(root).resolve()==state/'.helene/first-start.json'
dump(first_start.receipt(root),{'format':first_start.FORMAT,'state':'completed','data':cfg['tree'],'completed_at':datetime.datetime.now(datetime.timezone.utc).isoformat()})
identity={'format':'helene-profile-identity.v1','id':'e'*32,'agent_name':'QA main','owner_name':'QA'}
dump(primary/'memory/.control/profile-identity.json',identity)

peer=agents.create(root,'Peer')
assert peer.tree.is_dir() and peer.tree.resolve().is_relative_to(profile/'agents')
assert peer.config.resolve()==state/'agents/peer/helene.json'
cfg_peer=agents.read_config(peer.config)
cfg_peer.update(mode='local',setup_complete=True,telegram={},agent={'name':'Peer'},owner={'name':'QA','room':'Peer'},model=model)
agents._write_config(peer.config,cfg_peer)
remote=d/'fixture'
for name in ('code','app','data/memory','base/tree','base/app'):(remote/name).mkdir(parents=True,exist_ok=True)
(remote/'code/qa_server_only.py').write_text('STAND = True')
(remote/'data/memory/server-only.txt').write_text('Remote memory')
rid='23341234abcd1234'
folder=back.places(cfgpath,rid)['payload']
folder.mkdir(parents=True,exist_ok=True)
archive=folder/'payload.zip'
dump(remote/'data/memory/.control/profile-identity.json',identity)
binding=dict(format='helene.return.v1',transfer_id='1'*24,return_id=rid,archive_sha='cd'*32,projects=[])
payload=carry_payload.create(archive,{n:remote/n for n in ('data','code','app','base')},metadata={'version':'4.0.3','config':cfg,'git':[],**binding})
deploy={'directory':'/srv/helene-qa','project':'helene','container':'helene','port':8094}
raw={'host':'localhost','port':22,'login':'qa','deployment':deploy}
row={'id':'1'*24,'phase':'ready','archive_sha':'cd'*32,'destination':['localhost',22,'qa'],'fingerprint':'SHA256:fixture','version':'4.0.3','deployment':deploy,
     'return':{'phase':'downloaded','id':rid,'projects':[],'remote':{'sha256':payload['sha256'],'bytes':archive.stat().st_size,'version':'4.0.3','archive':'/srv/snapshot.zip','exclusions':[]}}}
row['return']['remote']['format']=binding['format']
dump(primary/'memory/.state/server-transfer.json',row)
windows=[]
# Windows embedded Python ignores the directory of this fixture script.
sys.path.append(str(d))
from ui_diagnostics import WindowDiagnostics
reports = []
step='first-open'
def stage(label):
    global step
    step=label
    for report in reports: report.stage=label

def launch(phase):
    # Never persist or forward raw app logs, even on a failed flight.
    process=subprocess.Popen([str(exe),'-Bu',str(d/'ui_window.py'),phase],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    windows.append(process)
    reports.append(WindowDiagnostics(process.stdout,step))
    return process
def observation(phase,kind):
    path=out/(phase+'-'+kind+'.json')
    def state():
        failure=out/(phase+'-error.json')
        if failure.exists():raise AssertionError('Native DOM probe failed')
        if path.is_file():return json.loads(path.read_text(encoding='utf8'))
        if windows[-1].poll() is not None:raise AssertionError('window exited '+str(windows[-1].returncode))
    return wait(state)
def close_view(proc):
    from localharness.migration_windows import request_python_exit
    request_python_exit(root,proc.pid,observer_only=True)
    assert proc.wait(timeout=30)==0
first=launch('first')
owner=None
def pid(agent):
    return owner.status()['agents'].get(agent,{}).get('pids',{}).get('runner')
def command(action,**opts):
    return owner.invoke('server_transfer',{'action':action,'request':json.dumps({**raw,'expected_config':str(cfgpath),**opts})})
try:
    observation('first','opened')
    descriptor=session_host.read(session_host.control_path(root))
    assert session_host.process_state(descriptor)=='alive' and Path(descriptor['program']).resolve()==root
    owner=session_host.SessionClient(root,descriptor,lambda *args:None)
    generation=owner.descriptor['generation']
    assert entered.wait(105), 'Peer did not enter the local provider'
    stage('peer-sql')
    epoch=peer_epoch(peer)
    stage('return-main')
    before=pid(peer.id); active=wait(lambda:manifests(peer.tree))
    assert before and len(active)==1 and not pid('main')
    runid=next(iter(active))
    assert back.code_scope(cfgpath,root)['agents']==[peer.id]
    result=command('return',projects=[],shared_code=None)
    assert result['ok'] and result['restart']=='profile'
    cfg=agents.read_config(cfgpath)
    assert Path(cfg['code']).resolve()==root/'tree' and not (root/'tree/qa_server_only.py').exists()
    assert result['code']['private'] and (Path(result['code']['review_copy']['code'])/'qa_server_only.py').is_file()
    assert (Path(cfg['tree'])/'memory/server-only.txt').is_file() and cfg['return_pending']
    assert json.loads((Path(cfg['tree'])/'memory/.control/profile-identity.json').read_bytes())['id']==identity['id']
    assert not pid('main') and pid(peer.id)==before
    result=command('resume-returned')
    assert result['ok'] and pid('main') and pid(peer.id)==before
    stage('main-birth')
    main_tree=Path(cfg['tree'])
    # Never stop a runner halfway through its initial turn. The peer remains
    # blocked in the provider throughout the targeted Main restart.
    assert main_called.wait(100)
    main_run=wait(lambda:complete(main_tree))
    stage('first-switch')
    (out/'main-ready').touch()
    observation('first','selected')
    from deskd import control
    initial_main=pid('main')
    stage('main-restart')
    control.ask(main_tree,'runner')
    wait(lambda:pid('main') and pid('main')!=initial_main)
    assert pid(peer.id)==before and not release.is_set()
    wait(lambda:complete(main_tree,main_run))
    close_view(first)
    assert pid(peer.id)==before
    stage('second-open')
    second=launch('second')
    observation('second','opened');observation('second','selected')
    assert session_host.read(session_host.control_path(root))['generation']==generation
    assert len(manifests(peer.tree))==1 and pid(peer.id)==before
    linux=sys.platform.startswith('linux')
    linux_receipt={}
    if linux:
        from localharness import session_exit
        def managed_window():
            for line in subprocess.check_output(['wmctrl','-lp'],text=True).splitlines():
                fields=line.split(None,4)
                if len(fields)==5 and fields[2]==str(second.pid) and fields[4]=='Hélène':
                    return fields[0]
        xid=wait(managed_window)
        def iconic():
            text=subprocess.check_output(['xprop','-id',xid,'WM_STATE','_NET_WM_STATE'],text=True)
            return 'Iconic' in text and '_NET_WM_STATE_HIDDEN' in text and '_NET_WM_STATE_SKIP_TASKBAR' not in text
        def restore():
            subprocess.run(['wmctrl','-ia',xid],check=True)
            wait(lambda:'Normal' in subprocess.check_output(['xprop','-id',xid,'WM_STATE'],text=True))
            wait(lambda:int(subprocess.check_output(['xdotool','getactivewindow']))==int(xid,16))
            assert managed_window()==xid and second.poll() is None
        def still_running():
            assert pid(peer.id)==before and pid('main')==final_main_before
            assert owner.status()['session']['generation']==generation
            assert not session_exit.requested(root) and managed_window()==xid
        final_main_before=pid('main')
        (out/'minimize-active').touch()
        wait(iconic);still_running();restore()
        for i in range(3):
            subprocess.run(['xdotool','windowactivate','--sync',xid],check=True)
            subprocess.run(['xdotool','key','--clearmodifiers','--delay','150','alt+F4'],check=True)
            wait(iconic);still_running()
            if i<2:restore()
        linux_receipt=dict(xid=xid,window_pid=second.pid,first_close_iconic=True,
                           alt_f4_iconic=True,alt_f4_repeats=3,listed_in_taskbar=True,session_generation_unchanged=True)
    stage('peer-complete')
    release.set();wait(lambda:complete(peer.tree,runid))
    if linux:
        assert iconic()
        still_running()
        restore()
        linux_receipt['completed_while_minimized']=runid
        linux_receipt['restored_same_window']=True
    assert len(manifests(peer.tree))==1 and pid(peer.id)==before
    after=pid(peer.id)
    final_main=pid('main')
    stage('owner-stop')
    owner.invoke('owner_control',{'action':'panic'})
    wait(lambda:not pid(peer.id) and not pid('main'),60)
    stage('owner-resume')
    owner.invoke('owner_control',{'action':'resume'})
    wait(lambda:pid(peer.id) and pid('main'))
    stage('resumed-channel')
    (out/'both-ready').touch()
    observation('second','resumed')
    wait(lambda:complete(main_tree,main_run) and complete(peer.tree,runid))
    assert peer_epoch(peer)==epoch
    linux_receipt['peer_sql_epoch_preserved']=True
    stage('selected-processes')
    profiles=selected_profiles(owner)
    dump(d/'before-replacement.json',dict(profiles=profiles,generation=generation,epoch=epoch,peer_run=runid,main_run=main_run))
    linux_receipt.update(selected_processes=True,review_copy=True)
    if os.name!='nt':
        linux_receipt['profile_status_window']=True
        linux_receipt['status_screenshot']=(out/'profile-status.png').is_file()
    stage('quit')
    (out/('quit-explicit' if linux else 'close-real')).touch()
    def visible_win():
        import ctypes
        types=ctypes.wintypes
        user=ctypes.windll.user32
        shown=[]
        @ctypes.WINFUNCTYPE(types.BOOL,types.HWND,types.LPARAM)
        def inspect(hwnd,unused):
            pid=types.DWORD()
            user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
            if pid.value==second.pid and user.IsWindowVisible(hwnd):
                title=ctypes.create_unicode_buffer(256)
                user.GetWindowTextW(hwnd,title,256)
                if title.value=='Hélène':shown.append(hwnd)
            return True
        user.EnumWindows(inspect,0)
        return bool(shown)
    if os.name=='nt':
        import ctypes.wintypes
        wait(lambda:not visible_win(),45)
    else:assert second.wait(timeout=60)==0
    if sys.platform.startswith('linux'):
        wait(lambda:session_host.process_state(owner.descriptor) in ('changed','absent'),60)
        closed='minimized to taskbar; explicit Quit exited session'
    else:
        assert owner.status()['session']['generation']==generation
        closed='hidden in tray' if second.poll() is None else 'view detached'
        if second.poll() is None:close_view(second)
        owner.shutdown(owner_exit=True)
        wait(lambda:session_host.process_state(owner.descriptor) in ('changed','absent'),60)
    from localharness import session_exit
    assert session_exit.requested(root)
    owner=None
    for report in reports:report.join()
    assert all(not r.active_cors for r in reports), 'CORS during active native use'
    dump(out/'result.json',dict(completed_main_run=main_run,both_births_verified=True,renderer_channel_verified=True,**linux_receipt,titlebar_close=closed,owner_exit_verified=True,peer_pid_before=before,peer_pid_after=after,main_pid=final_main,old_main_pid=initial_main,targeted_restart=True,global_stop_resume=True,completed_run=runid,profile_resume=True,shared_unchanged=True,target=sys.argv[1],arch=platform.machine(),transport='staged snapshot',reopened_same_session=True,switched_both_profiles=True))
finally:
    release.set()
    for proc in windows:
        if proc.poll() is None:
            try:close_view(proc)
            except Exception:proc.terminate();proc.wait(timeout=10)
    if owner:owner.shutdown(owner_exit=True)
    server.shutdown()
    for report in reports:report.join()
    dump(out/'diagnostics.json',dict(step=step,windows=[r.result() for r in reports]))
