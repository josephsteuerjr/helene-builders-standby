"""Disposable CI runner only: exercise a clean native entry before native UI QA."""
from pathlib import Path
import hashlib, json, os, subprocess as sp, sys, time

D=Path(__file__).resolve().parent
seed=D/'desktop'
evidence=D/'evidence'/'seed.json'
target=sys.argv[1]
py='runtime/python.exe' if os.name=='nt' else 'runtime/bin/python3'
entry={'windows':'helene.exe','mac-arm':'Helene.app/Contents/MacOS/Helene',
       'mac-intel':'Helene.app/Contents/MacOS/Helene','debian':'helene','fedora':'helene'}[target]
if not __debug__ or os.environ.get('HELENE_NATIVE_QA')!='disposable':
    raise SystemExit('Requires a disposable CI runner')


def current(program):
    query='''import json,sys
from pathlib import Path
sys.path.insert(0,str(Path('app').resolve()))
from localharness import portable_seed
path=portable_seed.current()
print(json.dumps(str(path) if path else None))'''
    answer=json.loads(sp.check_output([program/py,'-B','-s','-c',query],cwd=program,timeout=120))
    return Path(answer).resolve(strict=True) if answer else None


def inventory(folder):
    result={}
    for here,dirs,files in os.walk(folder):
        for name in dirs+files:
            path=Path(here)/name
            assert not path.is_symlink()
            relative=path.relative_to(folder).as_posix()
            if name in dirs:
                result[relative]=None
            else:
                h=hashlib.sha256()
                with path.open('rb') as stream:
                    for block in iter(lambda:stream.read(1<<20),b''):h.update(block)
                result[relative]=h.hexdigest()
    return result


def phase(step):
    evidence.write_text(json.dumps({'step':step}),encoding='utf8')


phase('seed')
assert current(seed) is None
before=inventory(seed)
assert before and not (seed/'helene.json').exists()
phase('native-entry')
sp.run([seed/entry,'--prepare-only'],cwd=seed,timeout=570,check=True)
phase('private-root')
root=current(seed)
assert root and not root.is_relative_to(D) and not D.is_relative_to(root)
assert not (root/'helene.json').exists() and (root/entry).is_file()
assert (root/'python-app.json').read_bytes()==(seed/'python-app.json').read_bytes()
assert json.loads((root/'python-app.json').read_bytes())['version']=='3.10.0'
assert not (root/'app/python_app.py').samefile(seed/'app/python_app.py')
phase('seed-unchanged')
assert inventory(seed)==before
phase('detach')
for attempt in range(60):
    try:
        seed.rename(D/'retired-seed')
        break
    except PermissionError:
        if os.name!='nt' or attempt==59: raise
        time.sleep(.5)
assert not seed.exists() and current(root)==root
(D/'working-root.txt').write_text(str(root),encoding='utf8')
evidence.write_text(json.dumps(dict(version='3.10.0',private=True,unchanged=True,detached=True,launcher=True)),encoding='utf8')
sp.run([root/py,'-Bu',D/'ui_stand.py',target],cwd=D,check=True)
