import ast, glob, re, json, sys
ids=[]
for f in sorted(glob.glob('apps/**/*.py',recursive=True)):
    if any(x in f for x in ('tests_','testing.py','seed_demo','migrations')): continue
    tree=ast.parse(open(f,encoding='utf-8').read())
    for n in ast.walk(tree):
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id in('_','gettext','gettext_lazy') and n.args and isinstance(n.args[0],ast.Constant) and isinstance(n.args[0].value,str):
            ids.append(n.args[0].value)
for f in sorted(glob.glob('templates/**/*.html',recursive=True)):
    for m in re.finditer(r"\{%\s*trans\s+'([^']*)'\s*%\}",open(f,encoding='utf-8').read()): ids.append(m.group(1))
seen=[]; 
for i in ids:
    if i not in seen: seen.append(i)
json.dump(seen,open('/tmp/msgids.json','w'),ensure_ascii=False,indent=0)
print(len(seen))
