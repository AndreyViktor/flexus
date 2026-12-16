import re,subprocess,pathlib,sys
old=subprocess.run(['git','show','8c2184b:docs/PROGRESS.md'],capture_output=True,text=True,check=True).stdout
new=pathlib.Path('docs/PROGRESS.md').read_text()
split=lambda t: re.split(r'(?m)^(?=## )',t)
oh,os_=split(old)[0],split(old)[1:]; nh,ns=split(new)[0],split(new)[1:]
assert oh==nh,'cabeçalho mudou'
hist={}
for s in os_:
    t=re.findall(r'\bT[0-9]{3}\b',s.splitlines()[0])[0]
    hist.setdefault(t,[]).append(s.rstrip('\n'))
assert [s.splitlines()[0] for s in ns]==['## T051 · PROGRESS só com o que está em andamento'],'PROGRESS tem outra seção'
files=sorted(p.stem for p in pathlib.Path('docs/history/progress').glob('*.md'))
assert files==sorted(hist), 'arquivos diferentes'
for t,ss in hist.items():
    assert pathlib.Path(f'docs/history/progress/{t}.md').read_text()=='\n\n'.join(ss)+'\n', t
print(f'OK: cabeçalho igual, {sum(map(len,hist.values()))} seções em {len(hist)} arquivos, texto idêntico')
