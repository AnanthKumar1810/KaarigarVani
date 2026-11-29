"""Conservative bilingual command grammar and pure job-card state transitions."""
import re
import unicodedata
from copy import deepcopy

CATALOG = {
    'parts': ('Parts', 'పార్ట్స్', 'parts', 'part', 'పార్ట్స్', 'పార్టులు'),
    'labour': ('Labour', 'కూలి', 'labour', 'labor', 'కూలి', 'లేబర్', 'లేబరు'),
    'engine oil': ('Engine oil', 'ఇంజిన్ ఆయిల్', 'engine oil', 'oil', 'ఇంజిన్ ఆయిల్', 'ఆయిల్'),
    'brake cable': ('Brake cable', 'బ్రేక్ కేబుల్', 'brake cable', 'cable', 'బ్రేక్ కేబుల్', 'కేబుల్'),
    'clutch cable': ('Clutch cable', 'క్లచ్ కేబుల్', 'clutch cable', 'cable', 'క్లచ్ కేబుల్', 'కేబుల్'),
    'brake pads': ('Brake pads', 'బ్రేక్ ప్యాడ్లు', 'brake pads', 'pads', 'బ్రేక్ ప్యాడ్లు'),
}
ONES = dict(zip('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split(), range(20)))
TENS = dict(zip('twenty thirty forty fifty sixty seventy eighty ninety'.split(), range(20,100,10)))
TEL = dict(zip('సున్నా ఒకటి రెండు మూడు నాలుగు ఐదు ఆరు ఏడు ఎనిమిది తొమ్మిది పది పదకొండు పన్నెండు పదమూడు పద్నాలుగు పదిహేను పదహారు పదిహేడు పద్దెనిమిది పంతొమ్మిది'.split(),range(20)))
TEL.update(dict(zip('ఇరవై ముప్పై నలభై యాభై అరవై డెబ్బై ఎనభై తొంభై'.split(),range(20,100,10))))
TEL.update({'ఒక':1, 'ఒక్క':1, 'వంద':100, 'రెండువందలు':200, 'మూడువందలు':300, 'వెయ్యి':1000})
MAX_MONEY = 10_000_000  # Rs 100,000 per field; integer paise throughout.
MAX_TOTAL = 50_000_000

class RuleError(ValueError):
    pass

def normalize(s, *, trim_sentence=True):
    s = unicodedata.normalize('NFKC', s).casefold()
    s = ''.join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in s)
    s=' '.join(s.split())
    return s.rstrip(' .!?।') if trim_sentence else s

def amount(raw):
    s = normalize(raw,trim_sentence=False)
    s = re.sub(r'^(?:₹|rs\.?|inr)\s*','',s,count=1).strip()
    s = re.sub(r'\s*(?:rupees?|రూపాయలు|రూపాయలకు|కి|కు)$','',s,count=1).strip()
    if s.startswith('.') and re.fullmatch(r'\.[0-9]{1,2}',s): s='0'+s
    if '₹' in s or re.search(r'(?<![a-z])-|-(?![a-z])',s): raise RuleError('Use one clear positive amount.')
    if re.fullmatch(r'(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3})(?:\.[0-9]{1,2})?',s):
        rupees, _, fraction = s.replace(',','').partition('.')
        value = int(rupees)*100+int((fraction+'00')[:2])
    else:
        toks = s.replace('-', ' ').split()
        if 'and' in toks:
            i = toks.index('and')
            if toks.count('and') != 1 or i == 0 or i == len(toks)-1 or toks[i-1] not in {'hundred','thousand'}:
                raise RuleError('Use one clear amount, for example ₹250.')
            toks = toks[:i]+toks[i+1:]
        def small(xs):
            if not xs: return 0
            v = {**ONES, **TENS, **TEL}.get(xs[0],-1)
            if len(xs)==1 and v>=0: return v
            tail = {**ONES, **TEL}.get(xs[-1],-1)
            if len(xs)==2 and v in range(20,100,10) and 0<tail<10: return v+tail
            raise RuleError('Use one clear amount, for example ₹250.')
        subtotal = 0
        for scale, names in [(1000, {'thousand','వేలు','వేల'}),(100, {'hundred','వంద','వందలు','వందల'})]:
            locations = [i for i,x in enumerate(toks) if x in names]
            if len(locations)>1: raise RuleError('Use one clear amount.')
            if locations:
                i = locations[0]
                m = small(toks[:i]) if i else (1 if toks[i] == 'వంద' else 0)
                if not 0<m<(100 if scale==1000 else 10): raise RuleError('Use one clear amount.')
                subtotal += m*scale
                toks = toks[i+1:]
        tail = small(toks)
        if subtotal and tail>=100: raise RuleError('Use one clear amount.')
        value = (subtotal+tail)*100
    if not 0 < value <= MAX_MONEY:
        raise RuleError('Enter an amount from ₹0.01 to ₹100,000.')
    return value

def price(v):
    whole, fraction = divmod(v,100)
    return str(whole) if not fraction else f'{whole}.{fraction:02d}'

def initial():
    return {'items': {}, 'paid': 0, 'finalized': False}

def totals(s):
    total = sum(s['items'].values())
    return {'total':total, 'paid':s['paid'], 'due':total-s['paid']}

def say(s, lang):
    t=totals(s)
    if lang == 'te-IN':
        return f"మొత్తం {price(t['total'])} రూపాయలు. చెల్లింపు {price(t['paid'])} రూపాయలు. బాకీ {price(t['due'])} రూపాయలు."
    return f"Total {price(t['total'])} rupees. Paid {price(t['paid'])} rupees. Balance due {price(t['due'])} rupees."

def match_item(query, items, kind):
    q = normalize(query)
    pool = CATALOG if kind=='add' else items
    matches = [k for k in pool if q in CATALOG[k][2:]]
    if len(matches)==1: return matches[0]
    if len(matches)>1: raise RuleError('Which item? Say its full name: '+', '.join(CATALOG[k][0] for k in matches)+'. Nothing changed.')
    raise RuleError('Item not found. Use an exact item name from the job card or catalogue. Nothing changed.')

def parse(text, s):
    fixed = {
        'confirm': {'confirm','confirm change','నిర్ధారించు'},
        'cancel': {'cancel','no','రద్దు','కాదు'},
        'undo': {'undo','వెనక్కి తీసుకో'},
        'finish': {'finish','finalize','final save','save job card','సేవ్ చేయి','పూర్తి చేయి'},
        'read': {'read balance','read back','repeat','say that again','మళ్లీ చెప్పు','మళ్ళీ చెప్పు','balance','total','మొత్తం చెప్పు','బాకీ చెప్పు','బాకీ','మొత్తం'},
    }
    text=normalize(text)
    if text in {'yes','yeah','okay','ok','hmm','uh huh','yep','అవును','సరే','ఊ','హ్మ్'}:
        return [{'kind':'filler'}]
    for op, phrases in fixed.items():
        if text in phrases: return [{'kind':op}]
    parts = re.split(r'\s*;\s*|\s*,\s+(?=[^\d])|\s+and\s+then\s+|\s+తర్వాత\s+', text)
    if len(parts)>5 or any(not x for x in parts):
        raise RuleError('Use one to five complete action phrases, separated by semicolons.')
    actions=[]
    for cmd in parts:
        def m(pattern): return re.fullmatch(pattern,cmd)
        if (x:=m(r'(?:record payment|payment|paid|advance|చెల్లింపు|అడ్వాన్స్) (.+)')) or (x:=m(r'(.+?) (?:paid|చెల్లించారు|చెల్లించాను)')):
            actions.append({'kind':'pay','value':amount(x[1])}); continue
        if (x:=m(r'(?:remove|delete|తీసేయి) (.+)')) or (x:=m(r'(.+?) (?:తీసేయి|తీసివేయి)')):
            kind,target,v='remove',x[1],None
        elif (x:=m(r'(?:change|set) (.+?) to (.+)')):
            kind,target,v='set',x[1],x[2]
        elif (x:=m(r'(.+?) (?:మార్చు|చేయి)')):
            body=x[1]
            aliases=sorted({a for item in CATALOG.values() for a in item[2:]},key=len,reverse=True)
            alias=next((a for a in aliases if body.startswith(a+' ')),None)
            if not alias: raise RuleError('Item not recognized. Use its full name and amount.')
            kind,target,v='set',alias,body[len(alias):].strip()
        elif (x:=m(r'(increase|decrease) (.+?) by (.+)')):
            kind,target,v=('inc' if x[1]=='increase' else 'dec'),x[2],x[3]
        else:
            body = re.sub(r'^(?:add|జోడించు) | (?:జోడించు|వేయి)$','',cmd)
            # Match full aliases longest-first so "brake cable" isn't treated as "cable".
            aliases = sorted({a for data in CATALOG.values() for a in data[2:]}, key=len, reverse=True)
            alias=next((a for a in aliases if body.startswith(a+' ')),None)
            if not alias: raise RuleError('Command not recognized. Try “add parts 150”, “change labour to 250”, or “బాకీ చెప్పు”. Nothing changed.')
            kind,target,v='add',alias,body[len(alias):].strip()
        future = dict(s['items'])
        for a in actions:
            if a['kind']=='add': future[a['item']]=a['value']
            if a['kind']=='remove': future.pop(a['item'],None)
        action = {'kind':kind, 'item':match_item(target,future,kind)}
        if v is not None: action['value']=amount(v)
        actions.append(action)
    return actions

def apply(s, actions):
    n = deepcopy(s)
    if n['finalized']: raise RuleError('This job card is finalized. Start a new card for later work.')
    for a in actions:
        k = a['kind']
        if k=='finish':
            if not n['items']: raise RuleError('Add an item before finalizing the card.')
            n['finalized']=True
        elif k=='pay':
            n['paid']+=a['value']
        else:
            name = a['item']
            if k=='add':
                if name in n['items']: raise RuleError(f"{CATALOG[name][0]} is already on this card. Say “change {name} to …”; nothing was added.")
                n['items'][name]=a['value']
            elif k=='remove': del n['items'][name]
            else:
                v = a['value'] if k=='set' else n['items'][name]+(a['value'] if k=='inc' else -a['value'])
                if not 0 < v <= MAX_MONEY: raise RuleError('The new price would be outside the allowed range.')
                n['items'][name]=v
    t=totals(n)
    if t['total']>MAX_TOTAL or t['due']<0: raise RuleError('That would leave a negative balance or exceed the card limit. Nothing changed.')
    return n

def describe(a, s):
    k=a['kind']; item=CATALOG[a['item']][0] if 'item' in a else ''
    if k=='finish': return 'Finalize and lock this card'
    if k=='remove': return f'Remove {item}'
    if k=='pay': return f'Record payment ₹{price(a["value"])}'
    if k=='add': return f'Add {item} at ₹{price(a["value"])}'
    if k=='set': return f'Set {item} to ₹{price(a["value"])}'
    return f'{k.replace("inc","Increase").replace("dec","Decrease")} {item} by ₹{price(a["value"])}'

def proposal_text(actions,lang):
    if lang != 'te-IN':
        return 'Please review. '+'. '.join(describe(a,{}) for a in actions)+'. Say confirm change, or cancel.'
    parts=[]
    for a in actions:
        k=a['kind']; name=CATALOG[a['item']][1] if 'item' in a else ''
        amt=price(a['value']) if 'value' in a else ''
        parts.append({
            'finish':'ఈ జాబ్ కార్డు ఖరారు చేయండి',
            'remove':f'{name} తీసివేయండి',
            'pay':f'{amt} రూపాయల చెల్లింపు నమోదు చేయండి',
            'add':f'{name} {amt} రూపాయలకు జోడించండి',
            'set':f'{name} ధర {amt} రూపాయలకు మార్చండి',
            'inc':f'{name} ధర {amt} రూపాయలు పెంచండి',
            'dec':f'{name} ధర {amt} రూపాయలు తగ్గించండి',
        }[k])
    return 'మార్పు చూడండి. '+'. '.join(parts)+'. నిర్ధారించు లేదా రద్దు అని చెప్పండి.'
