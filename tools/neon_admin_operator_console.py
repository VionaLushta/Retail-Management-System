"""Interactive companion to the separately approved coordinator."""

def main():
 """Task-local operator console. No input/password output is captured or saved."""
 import json,os,subprocess,sys,time
 from pathlib import Path
 ROOT=Path(os.environ['RETAIL_OPERATOR_METADATA']).resolve()
 REPO=Path(__file__).resolve().parents[1]
 sys.path.insert(0,str(REPO))
 from backend.bootstrap_diagnostics import write_outcome_once
 DIAGNOSTIC_PATH=ROOT/'bootstrap_diagnostic.json'
 def write(name,data):
  if name=='tool_result.json':
   return write_outcome_once(ROOT/name,data['code'],data['reason'],diagnostic_path=DIAGNOSTIC_PATH)
  p=ROOT/name;tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(data));tmp.replace(p)
 try:
  if not (sys.stdin.isatty() and sys.stdout.isatty()):
   write('tool_result.json',{'code':1,'reason':'interactive_terminal_unavailable'})
   raise SystemExit(1)
  print('Retail Management System - single approved diagnostic attempt')
  print('Enter all personal details and passwords ONLY in this terminal, not in chat.')
  print('The database role is still disabled. Press Enter when ready to start.')
  print('The operation cancels after five minutes without readiness.')
  input()
  write('ready.json',{'ready':True})
  print('Rechecking the approved target and activating the short-lived login...')
  while not (ROOT/'activated.json').exists():
   if (ROOT/'finished.json').exists():
    print('Operation stopped before tool execution. See the report in chat.')
    input('Press Enter to close. ');raise SystemExit(1)
   time.sleep(.5)
  clean={k:v for k,v in os.environ.items() if not(k.startswith(('PG','API_PG','NEON_')) or k in ('DB_ENV','APP_ENV'))}
  clean['RETAIL_BOOTSTRAP_DIAGNOSTIC_PATH']=str(DIAGNOSTIC_PATH)
  # Real reviewed module, real terminal input, explicit --execute; no substitutions.
  result=subprocess.run([sys.executable,'-B','-m','backend.bootstrap_neon_admin','--execute'],cwd=REPO,env=clean)
  write('tool_result.json',{'code':result.returncode,'reason':'reviewed_tool_exited'})
  print('Provisioning tool exited. Bootstrap access is being retired now.')
  while not (ROOT/'finished.json').exists():time.sleep(.5)
  summary=json.loads((ROOT/'finished.json').read_text())
  if summary.get('retirement_succeeded'):
   print('Bootstrap role retired. Application users:',summary.get('users_count','not verified'))
  else:print('STOP: retirement or verification needs attention. See the report in chat.')
  input('Press Enter to close this window. ')
 except (Exception,KeyboardInterrupt):
  write('tool_result.json',{'code':1,'reason':'operator_console_cancelled'})


if __name__ == '__main__':
 main()
