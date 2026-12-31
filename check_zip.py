from pathlib import Path,PurePosixPath
import json,hashlib,zipfile,io,sys,os
import subprocess
if not __debug__: raise RuntimeError('Assertions required')
base=Path('stand/artifact');dest=Path('stand/evidence');dest.mkdir(exist_ok=True,parents=True)
def digest(p):
 with p.open('rb') as f:return hashlib.sha256(f.read()).hexdigest() if p.stat().st_size<100000000 else stream(f)
def stream(f):
 h=hashlib.sha256()
 for b in iter(lambda:f.read(1<<20),b''):h.update(b)
 return h.hexdigest()
def sha(b):return hashlib.sha256(b).hexdigest()
commit='6c50a98d2e6e153383828c7181d161acedecf4f3';ver='4.0.2';prefix='Helene-4.0.2-source/';src=base/'Helene-4.0.2-source.zip';assert digest(src)=='c00b636efd57feeb6d974d3667b75ead576b72ed43bf138aafd56be9d833d03c'
receipt,=[p for p in base.glob('*.json') if not p.stem.endswith('-native')];target=receipt.stem;meta=json.loads(receipt.read_bytes());native=json.loads((base/(target+'-native.json')).read_bytes());asset=os.environ['ASSET'];pkg=base/asset;server=target=='server-linux-arm64'
assert len(list(base.iterdir()))==4 and meta['source_commit']==native['commit']==commit and target==meta['target']==native['target'] and native['packaged_python']==(not server)
assert asset==meta['asset'] and pkg.stat().st_size==meta['size'] and digest(pkg)==meta['sha256']
with zipfile.ZipFile(src) as s,zipfile.ZipFile(pkg) as z:
 def read(a):return z.read('Helene/'+a)
 def original(a):return s.read(prefix+a)
 lock=json.loads(original('release/inputs.json'));inp=lock['targets'][target];assert inp['asset'].replace(lock['version'],ver)==asset and meta['input_sha256']==inp['sha256']
 assert z.testzip() is None and s.testzip() is None
 names=z.namelist();assert len(names)==len(set(names)) and all(n.startswith('Helene/') and '..' not in PurePosixPath(n).parts and '\\' not in n for n in names)
 passport=json.loads(read('relay-product/BUILD-PASSPORT.json'));origin=json.loads(read('RELEASE-ORIGIN.json'));info=json.loads(read('python-app.json'))
 assert origin['source_commit']==passport['source_commit']==commit and origin['version']==info['version']==ver and passport['edition']=='helene-'+ver and passport['version']=='1.6.0' and passport['native_platform']==info['target'] and origin['source_archive']==src.name
 release=json.loads(original('desk/localharness/relay-release.json'))
 assert release['version']==passport['version'] and passport['base_commit']==release['source_commit']=='d50169b610e0243ce8b61961038603fed6f4bdf0'
 vps_hash=None
 if not server:
  for path in ('resources/first-start.html','windows_start.py','first_start_window.py'):
   assert read('app/'+path)==original('desk/'+path),path
  assert info['delivery']=='portable' and info['desktop_profile']=='helene-desktop-profile.v1' and 'portable_seed' not in info and 'Helene/helene.json' not in names and info['bundled_relay_source_commit']==passport['upstream_commit']
  folder='server/relay-linux-x86_64/'
  vps=json.loads(read(folder+'BUILD-PASSPORT.json'));elf=read(folder+'praxis-relay-headless')
  assert elf[:6]==b'\x7fELF\x02\x01' and elf[18:20]==b'\x3e\x00'
  assert vps['format']=='helene-server-relay.v1' and vps['target']==vps['native_platform']=='linux-x86_64'
  assert all(vps[k]==passport[k] for k in ('product','version','edition','base_commit','source_commit'))
  vps_hash=sha(elf);assert vps_hash==vps['sha256']==vps['binary']['sha256']
  for name in ('LICENSE','LICENSE-APACHE','NOTICE'):assert read(folder+name)==original('release/embedded-relay/'+name)
  assert not any(n.startswith(('Helene/data/','Helene/agents/','Helene/.helene/','Helene/desktop/')) for n in names)
  assert not set(names).intersection('Helene/'+n for n in ('kit-birth.json','portable-program.json','python-migration.json'))
 for name in ['server/Dockerfile','server/import_agent.py','server/transfer_return.py','server/transfer_recover.py','server/install.sh','server/updater/updater.py','server/updater/life_admission.py','server/updater/image_relay.py']:
  assert read(name)==original('desk/'+name),name
 for project,directory in [('app','static'),('mobile','mobile'),('miniapp','miniapp')]:
  stem='desk/'+project+'/dist/'
  outputs={path[len(stem):]:h for path,h in meta['frontends'].items() if path.startswith(stem)}
  assert 'index.html' in outputs
  for path,h in outputs.items():assert sha(read('app/'+directory+'/'+path))==h,path
 assert bool(info.get('server'))==server and (info.get('distribution')=='fedora')==(target=='fedora-x86_64')
 assert sha(read('relay-product/'+passport['binary']['name']))==passport['binary']['sha256'];assert sha(read(origin['map']))==origin['map_sha256']
 sub=read('relay-product/source.zip');assert sha(sub)==passport['source_archive_sha256']
 with zipfile.ZipFile(io.BytesIO(sub)) as relay:
  expected={n[len(prefix+'release/embedded-relay/'):] for n in s.namelist() if n.startswith(prefix+'release/embedded-relay/')}
  assert len(relay.namelist())==len(expected) and set(relay.namelist())==expected and all(relay.read(n)==original('release/embedded-relay/'+n) for n in expected)
 scope=json.loads(original('desk/qa/server-only-tests.json'))
 for name,row in scope.items():
  assert row['reason'] and sha(original('praxis/'+name))==row['sha256']
  assert 'Helene/tree/'+name not in names
  if not server:
   assert read('verification/repository/praxis/'+name)==original('praxis/'+name)
   assert 'Helene/verification/repository/live/'+name not in names
 assert read('app/resources/update-inspection.json')==original('desk/resources/update-inspection.json')
 if not server:
  manifest=json.loads(read('verification/manifest.json'))
  assert manifest['source_declared_edition_test_skips']['source_sha256']==sha(original('desk/qa/update-test-skips.json'))
 files={}
 for n in s.namelist():
  path=n[len(prefix):]
  if path.startswith('helene/core/') and path.endswith(('.py','.json')):files['tree/'+path[12:]]=path
  if path.startswith(('desk/localharness/','desk/deskd/','desk/lang/')) and path.endswith(('.py','.json')) and path!='desk/lang/stamps.json':files['app/'+path[5:]]=path
 for n in ['deskapp','python_app','python_migrate','recover_core']:files['app/'+n+'.py']='desk/'+n+'.py'
 assert len(files)==1143
 for dst,source in files.items():assert read(dst)==original(source),dst
 if not server:
  for where,n in [('tree/','code-upstream.zip'),('app/','app-upstream.zip')]:
   with zipfile.ZipFile(io.BytesIO(read(n))) as backup:
    for dst,source in files.items():
     if dst.startswith(where):assert backup.read(dst[len(where):])==original(source),dst
  for n in ['build','source_archive','privacy']:assert read('verification/repository/release/'+n+'.py')==original('release/'+n+'.py')
  assert len([n for n in names if n.startswith('Helene/verification/repository/desk/app/test/browser/') and n.endswith('.browser.mjs')])==8
  assert not any(n.startswith('Helene/verification/repository/desk/app/test/') and n.count('/')==6 and n.endswith('.browser.mjs') for n in names)
 assert all(read(n) for n in ['LICENSE','NOTICE','START-HERE.md','tree/LICENSE','tree/NOTICE','relay-product/NOTICE','relay-product/LICENSE'])
 result=dict(target=target,source=digest(src),asset=asset,sha256=meta['sha256'],size=meta['size'],members=len(names),exact_files=len(files),upstream=not server,crc=True,relay=passport['version'],relay_commit=passport['base_commit'],commit=commit,native=native)
 result['vps_sha256']=vps_hash
 if not server:
  tool=Path('portable_folder.py')
  assert tool.read_bytes()==original('release/portable_folder.py')
  manual=pkg.with_name('Portable-'+asset)
  assert not manual.exists()
  env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP')}
  subprocess.run([sys.executable,'-IB',tool,pkg],env=env,check=True)
  top='Helene '+ver+'/'
  with zipfile.ZipFile(manual) as portable:
   assert len(portable.namelist())==len(names)
   assert set(portable.namelist())=={top+n[len('Helene/'):] for n in names}
   for n in names:
    a=z.getinfo(n);b=portable.getinfo(top+n[len('Helene/'):])
    assert (a.file_size,a.external_attr,a.create_system)==(b.file_size,b.external_attr,b.create_system)
    with z.open(a) as left,portable.open(b) as right:assert stream(left)==stream(right),n
  result['portable']=dict(asset=manual.name,size=manual.stat().st_size,sha256=digest(manual),prefix=top,
                          identical_members=len(names),modes_checked=True)
 print(result);(dest/'checked.json').write_text(json.dumps(result))
