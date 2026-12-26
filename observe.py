from pathlib import Path as P
import json,subprocess as s,sys,re
record=json.loads(P('stand/evidence/checked.json').read_bytes());assert record['exact_files']==992
cmd=[sys.executable,'-Bu','upgrade_wave5.py','--old','Helene-3.6.0.zip','--new','stand/artifact/Helene-3.7.0.zip','--work','D:/u','--sha256',record['sha256'],'--lanes','4']
rows=[];trace=[]
with s.Popen(cmd,stdout=s.PIPE,stderr=s.STDOUT) as job:
 for line in job.stdout:
  text=line.decode('utf8','replace').strip()
  if text.startswith('{'):
   try: event=json.loads(text)
   except ValueError: continue
   if event.get('event') not in ('archives','unpacked','held_before_finish','verification_requested','held_without_review','actual_battery','offline_fixture_review','prepared','applied','interrupted_startup_recovered','restored'):continue
   event.pop('diagnostic',None);rows.append(event);print(event,flush=True)
  elif re.match('^File ',text):trace.append(text.split('/')[-1].split(chr(92))[-1][:120])
  elif re.match(r'^\w+Error:',text):trace.append(text.split(':')[0]);print(trace[-6:])
 rc=job.wait()
if P('D:/u/failures.json').exists():P('failures.json').write_bytes(P('D:/u/failures.json').read_bytes())
results={'events':rows,'trace':trace,'code':rc};P('report.json').write_text(json.dumps(results,indent=2));assert rc==0 and rows[-1]['event']=='restored'
