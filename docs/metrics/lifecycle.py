"""Lifecycle metrics of tasks, from cycle logs and session transcripts. Read only.
usage: lifecycle.py collect LOG... | guard LOG PID_PATTERN
Every value is observed unless its key ends in _estimated. None = not available."""
import collections, glob, json, os, re, subprocess, sys, time
HOME = os.path.expanduser('~/.claude/projects/*/')
# USD per million: uncached input, 5m write, 1h write, read, output. API list prices, standard speed.
PRICE = {'claude-opus-5-5': (4, 5, 8, .2, 20), 'claude-sonnet-5-5': (2, 2.5, 4, .1, 10),
         'claude-haiku-5-5': (.1, .125, .2, .01, .5), 'claude-fable-5-2': (8, 10, 16, .2, 40)}

def transcript(sid):
    found = glob.glob(f'{HOME}{sid}.jsonl')
    rows = []
    for path in found + glob.glob(f'{HOME}{sid}/subagents/*.jsonl'):
        for line in open(path, encoding='utf-8'):
            try: rows.append(json.loads(line))
            except ValueError: pass
    return rows

def session(sid):
    calls, sent, tools, errors, outside = {}, set(), collections.Counter(), 0, 0
    asked = set()
    for e in transcript(sid):
        if e.get('type') == 'api-request' and 'model' in (e.get('params') or {}):
            p = e['params']; sent.add((p['model'], (p.get('output_config') or {}).get('effort'), e.get('querySource')))
        m = e.get('message')
        if not isinstance(m, dict): continue
        if e.get('type') == 'assistant' and m.get('usage'): calls[m['id']] = (m['model'], m['usage'], e.get('effort'))
        for b in m['content'] if isinstance(m.get('content'), list) else ():
            if b.get('type') == 'tool_use' and b['id'] not in asked:
                asked.add(b['id']); tools[b['name']] += 1
                outside += bool(b['input'].get('dangerouslyDisableSandbox'))
            elif b.get('type') == 'tool_result': errors += bool(b.get('is_error'))
    total, cost = collections.Counter(), 0
    contexts, served, efforts = [], set(), set()
    for model, u, effort in calls.values():
        if model == '<synthetic>': continue
        split = u.get('cache_creation') or {}
        one_hour = split.get('ephemeral_1h_input_tokens', 0)
        written = u.get('cache_creation_input_tokens') or 0
        n = (u.get('input_tokens') or 0, written - one_hour, one_hour, u.get('cache_read_input_tokens') or 0, u.get('output_tokens') or 0)
        for key, value in zip(('input_uncached', 'cache_write_5m', 'cache_write_1h', 'cache_read', 'output'), n): total[key] += value
        total['thinking'] += (u.get('output_tokens_details') or {}).get('thinking_tokens') or 0
        size = sum(n[:4]); contexts.append(size); served.add(model); efforts.add(effort)
        rate = PRICE.get(model)
        # Haiku 5.5 is billed at five times the rate above 100K of prompt.
        factor = 5 if model == 'claude-haiku-5-5' and size > 100_000 else 1
        cost = None if cost is None or rate is None else cost + factor * sum(a * b for a, b in zip(n, rate)) / 1e6
    return dict(models_served=sorted(served), effort_sent=sorted({str(x[1]) for x in sent}) or sorted(map(str, efforts)),
                model_calls=len(contexts), tokens=dict(total), first_context=contexts[0] if contexts else None,
                peak_context=max(contexts, default=None), tool_calls=dict(tools), tool_errors=errors,
                commands_outside_sandbox=outside, cost_usd_estimated=None if cost is None else round(cost, 4))

def read_log(path):
    """Split a cycle log into sessions, gate runs and stops."""
    current, out = None, dict(log=os.path.basename(path), sessions=[], gates=[], stops=[], red=[])
    stage = None
    for line in open(path, encoding='utf-8', errors='replace'):
        line = line.rstrip('\n')
        if m := re.match(r'Nova sessão (.+?) para (T\d+)(.*)', line):
            parts = re.findall(r'[\w.-]+', m[3])
            role = 'single' if not parts or parts[0].startswith(('claude-', 'gpt-')) else parts.pop(0)
            current = dict(task=m[2], role=role, model_configured=parts[0] if parts else None,
                           effort_configured=parts[1] if len(parts) > 1 else None)
            out['sessions'].append(current)
        elif (m := re.match(r'Sessão ([0-9a-f-]{36})$', line)) and current:
            if 'session' in current:  # Logs of the single-session runner announce the role only once.
                current = {**current, 'task': None}; out['sessions'].append(current)
                for key in ('finished', 'duration_seconds', 'cost_usd_cli', 'denials'): current.pop(key, None)
            current['session'] = m[1]
        elif m := re.match(r'(T\d+): sessão ([0-9a-f-]{36}) · ([\d.]+)s(.*)', line):
            if not current or current.get('session') != m[2]:  # Logs of the single-session runner do not announce the role.
                current = dict(task=m[1], role='single', model_configured=None, effort_configured=None, session=m[2])
                out['sessions'].append(current)
            current.update(task=m[1], finished=True, duration_seconds=float(m[3]))
            for key, pattern in (('cost_usd_cli', r'US\$ ([\d.]+)'), ('denials', r'recusas (\d+)')):
                if v := re.search(pattern, m[4]): current[key] = float(v[1])
        elif m := re.match(r'Gates da etapa (\w+) em (\w+)', line):
            stage = dict(stage=m[1], commit=m[2], after=current and f"{current['task']}/{current['role']}", results={}); out['gates'].append(stage)
        elif (m := re.match(r'(PASS|FAIL|BLOCKED|NOT_APPLICABLE)\s+(\S+) · (.*)', line)) and stage:
            t = re.search(r'([\d.]+)s$', m[3]); stage['results'][m[2]] = [m[1], float(t[1]) if t else None]
        elif line.startswith('RED confirmado'): out['red'].append(line)
        elif line.startswith('ERRO'): out['stops'].append(line)
    return out

def collect(paths):
    runs = []
    for path in paths:
        run = read_log(path)
        for s in run['sessions']: s.update(session(s['session']) if 'session' in s else {})
        runs.append(run)
    return runs

def mismatches(s):
    """Auxiliary models the CLI uses on its own appear in models_served only through subagents."""
    bad = []
    if s['model_configured'] and s.get('models_served') and s['models_served'] != [s['model_configured']]: bad.append(f"modelo {s['models_served']} em vez de {s['model_configured']}")
    if s['effort_configured'] and s.get('effort_sent') and s['effort_sent'] != [s['effort_configured']]: bad.append(f"esforço {s['effort_sent']} em vez de {s['effort_configured']}")
    return bad

if sys.argv[1] == 'collect': json.dump(collect(sys.argv[2:]), sys.stdout, ensure_ascii=False, indent=1)
else:
    while True:
        ended = any(l.startswith('exit=') for l in open(sys.argv[2], encoding='utf-8', errors='replace'))
        run = collect([sys.argv[2]])[0]
        found = [f"{s['task']} {s['role']}: {b}" for s in run['sessions'] for b in mismatches(s)]
        if found or ended:
            print('\n'.join(found) if found else 'modelo e esforço conferidos em ' + ', '.join(f"{s['role']}={s.get('models_served')}/{s.get('effort_sent')}" for s in run['sessions'])); break
        time.sleep(20)
