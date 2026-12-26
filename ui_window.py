"""Run the ordinary desktop entry, observing controls in its own native renderer."""
import sys, os, json, time, subprocess, threading
from pathlib import Path
D=Path(__file__).resolve().parent
root=D/'desktop'
sys.path[:0]=[str(root/'app'), str(root/'app/localharness')]
import python_app, webview
phase=sys.argv[1]
out=D/'evidence';out.mkdir(exist_ok=True)
def dump(name,v):
    (out/(name+'.json')).write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf8')
def wait(fn,seconds=120):
    deadline=time.monotonic()+seconds
    last=None
    while time.monotonic()<deadline:
        try:
            value=fn()
            if value:return value
        except Exception as exc:last=type(exc).__name__
        time.sleep(.23)
    raise AssertionError('Window observation timed out '+str(last))
def screenshot(name):
    file=out/(name+'.png')
    if sys.platform=='darwin':cmd=['screencapture','-x',str(file)]
    elif sys.platform=='win32':
        ps="Add-Type -AssemblyName System.Drawing;Add-Type -AssemblyName System.Windows.Forms;$r=[Windows.Forms.Screen]::PrimaryScreen.Bounds;$b=New-Object Drawing.Bitmap $r.Width,$r.Height;$g=[Drawing.Graphics]::FromImage($b);$g.CopyFromScreen($r.Location,[Drawing.Point]::Empty,$r.Size);$b.Save($args[0],[Drawing.Imaging.ImageFormat]::Png);$g.Dispose();$b.Dispose()"
        script=D/'screen.ps1';script.write_text(ps,encoding='utf-8')
        cmd=['powershell','-NoProfile','-File',str(script),str(file)]
    else:cmd=['import','-window','root',str(file)]
    result=subprocess.run(cmd,capture_output=True,timeout=15)
    return file.stat().st_size if file.is_file() else 0
def drive():
    w=webview.windows[0]
    def ev(script):
        if sys.platform.startswith('linux'):
            # On navigation the outgoing pywebview ready event can remain set
            # while Qt is already evaluating JS on the next document. Use the
            # backend's unwrapped primitive for our synchronous, JSON-only probes.
            raw=w.run_js('JSON.stringify(eval('+json.dumps(script)+'))')
            return json.loads(raw) if isinstance(raw,str) else raw
        return w.evaluate_js(script)

    def channel(identity):
        # The renderer must read the *actual* channel across origins. Neither
        # credentials nor response contents leave the JS environment.
        script="""(() => {
          const c=window.DESK_CONFIG_OVERRIDE;
          if(!c || c.agent_id!==%s || !c.base || !c.key)return false;
          if(!window.__acceptanceChannel){
            window.__acceptanceChannel='pending';
            const query='?key='+encodeURIComponent(c.key);
            Promise.all(['/api/state','/api/forge'].map(async p=>{
              const r=await fetch(c.base+p+query,{cache:'no-store'});
              if(!r.ok)throw 0;
              return await r.json();
            })).then(([state,forge])=>{
              window.__acceptanceChannel=state?.desk?.version==='3.7.0' && !!forge && !state?.brain?.last_error?'ok':'bad';
            }).catch(()=>{window.__acceptanceChannel='bad'});
          }
          return window.__acceptanceChannel;
        })()""" % json.dumps(identity)
        # One pair per observation; never leave an earlier success as proof.
        ev('delete window.__acceptanceChannel; true')
        def result():
            value=ev(script)
            return value if value in ('bad','ok') else False
        status=wait(result,45)
        assert status=='ok', 'Renderer channel failed'

    def selected(i):
        return ev("Boolean(document.querySelector('.agent-row.is-current[data-id="+i+"]') && document.querySelector('#app:not([hidden])') && window.DESK_CONFIG_OVERRIDE?.agent_id==="+json.dumps(i)+")")
    try:
        initial='peer' if phase=='first' else 'main'
        wait(lambda:selected(initial))
        channel(initial)
        def open_menu():
            ev("""(()=>{let b=document.querySelector('.agent-current'); if(!b.getClientRects().length || b.getBoundingClientRect().right<8){document.querySelector('#toggle-rail')?.click()} if(b.getAttribute('aria-expanded')!=='true')b.click();return true})()""")
        def switch(identity):
            ev("""(() => {
              if(window.__watchQA)return true;
              window.__watchQA=true;
              const orig=window.fetch;
              window.fetch=function(...a){
                const url=new URL(a[0]?.url || a[0],location.href);
                const name=['state','forge','chat','rooms','run','notes','session','commands','work'].find(x=>url.pathname.startsWith('/api/'+x))||'other';
                return orig.apply(this,a).catch(e=>{console.error('QA_REJECT_'+name);throw e});
              };
              addEventListener('pagehide',()=>console.error('QA_HIDE'));
              console.error('QA_SWITCH');return true;
            })()""")
            open_menu()
            wait(lambda:ev("Boolean(document.querySelector('.agent-row[data-id="+identity+"]').getClientRects().length)"))
            ev("document.querySelector('.agent-row[data-id="+identity+"]').click();true")
            wait(lambda:selected(identity))
            channel(identity)
            ev("console.error('QA_TARGET_OK');true")
            time.sleep(2)
        open_menu()
        proof={'phase':phase,'platform':sys.platform,'pid':os.getpid(),'initial':initial,'renderer':ev('navigator.userAgent'),
               'title':ev('document.title'),'width':ev('innerWidth'),'height':ev('innerHeight'),
               'menu':ev("Array.from(document.querySelectorAll('.agent-row'),n=>n.dataset.id)"),'screen_bytes':screenshot(phase)}
        assert set(proof['menu'])=={'main','peer'} and proof['width']>200 and proof['height']>200,proof
        dump(phase+'-opened',proof)
        if phase=='first':wait(lambda:(out/'main-ready').is_file(),210);switch('main')
        else:switch('peer');switch('main')
        dump(phase+'-selected',{'final':'main','pid':os.getpid()})
        if phase=='second':
            linux=sys.platform.startswith('linux')
            if linux:
                wait(lambda:(out/'minimize-active').is_file(),180)
                label=ev("document.querySelector('button[data-win=close]').getAttribute('aria-label')")
                assert label==ev("document.querySelector('button[data-win=minimize]').getAttribute('aria-label')")
                ev("setTimeout(()=>document.querySelector('button[data-win=close]').click(),50);true")
            wait(lambda:(out/'both-ready').is_file(),850)
            channel('main')
            switch('peer')
            switch('main')
            dump(phase+'-resumed',{'main':True,'peer':True})
            if linux:
                wait(lambda:(out/'quit-explicit').is_file(),180)
                ev("document.querySelector('button[data-view=settings]').click();true")
                wait(lambda:ev("Boolean(document.querySelector('.settings-tab[data-group=app]'))"))
                def quit_position():
                    return ev("""(() => {
                      const tab=document.querySelector('.settings-tab[data-group=app]');
                      if(!tab)return false;
                      if(tab.getAttribute('aria-selected')!=='true'){tab.click();return false;}
                      const quit=document.querySelector('[data-action=quit-application]');
                      if(!quit)return false;
                      quit.scrollIntoView({behavior:'instant',block:'center'});
                      const b=quit.getBoundingClientRect(),x=b.left+b.width/2,y=b.top+b.height/2;
                      if(!quit.contains(document.elementFromPoint(x,y)))return false;
                      return [Math.round(x*devicePixelRatio),Math.round(y*devicePixelRatio)];
                    })()""")
                pos=wait(quit_position)
                # Wait for Qt to present this stable, hit-testable position to the X server.
                for _ in range(15):
                    time.sleep(.22)
                    current=quit_position()
                    if current==pos and current:break
                    pos=current
                else:raise AssertionError('Quit control did not settle')
                xid=next(line.split()[0] for line in subprocess.check_output(['wmctrl','-lp'],text=True).splitlines()
                         if len(line.split(None,4))==5 and line.split(None,4)[2]==str(os.getpid()) and line.endswith('Hélène'))
                subprocess.run(['xdotool','mousemove','--sync','--window',xid,*map(str,pos)],check=True)
                time.sleep(.35)
                assert quit_position()==pos
                dump('quit-control',{'label':ev("document.querySelector('[data-action=quit-application]').textContent"),'close_label':label,'screen_bytes':screenshot('explicit-quit'),'hit_test':pos,'xid':xid})
                subprocess.run(['xdotool','click','1'],check=True)
                return
            wait(lambda:(out/'close-real').is_file(),180)
            assert ev("Boolean(document.querySelector('button[data-win=close]').getClientRects().length)")
            # Allow the JavaScript invocation to finish before its view is disposed.
            ev("setTimeout(()=>document.querySelector('button[data-win=close]').click(),50);true")

    except BaseException as exc:
        # No DOM, exception strings, traceback, channel keys or URLs in evidence.
        dump(phase+'-error',{'failed':True,'assertion':isinstance(exc,AssertionError)})
    # Parent retires this observer using the standard window-control endpoint.
start=webview.start
def instrument(*args,**kwargs):
    return start(drive,*args,**kwargs)
webview.start=instrument
sys.exit(python_app._main(['--root',str(root),'--agent','peer' if phase=='first' else 'main']))
