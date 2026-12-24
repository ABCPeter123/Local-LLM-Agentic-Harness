"""Verify a generated standalone app with a declarative browser plan."""
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import os
from pathlib import Path
import re
import shutil
import subprocess

from jarvis_visuals import PREVIEW_CSP


PLAN_PROMPT = (
    'Write independent acceptance checks from the user requirements before the app is built. '
    'Return a JSON object containing cases. Each case has a name and a steps array. Each starts in a fresh browser. '
    'Choose stable CSS selectors like #amount, #submit, .share. Step fields are op, selector, optional value and filter. '
    'Use fill, select, press with strings; click with no value; check and valid with booleans; '
    'value for the current value of an input or select, including color inputs. '
    'check changes a checkbox only. valid checks native input validation on an input, '
    'never an output. For invalid input, fill that input and use valid with false on the same selector. '
    'Use text to assert displayed results, including PASS and FAIL labels. '
    'Use text for exact rendered text, never for input values; contains for a visible substring; count for a number of matching elements '
    'with optional filter text; wait takes milliseconds up to 1500 in value. '
    'Use two or three focused cases with actual interaction and exact expected outcomes. '
    'Encode every value as a string. Use the user-provided examples and include a boundary case if applicable. '
    'Never test merely that controls exist.'
)

STEP_SCHEMA = {
    'type':'object','properties':{
        'op':{'enum':['fill','select','press','click','check','valid','value','text','contains','count','wait']},
        'selector':{'type':'string'},'value':{'type':'string'},'filter':{'type':'string'},
    },'required':['op','selector'],'additionalProperties':False,
}
PLAN_SCHEMA = {'type':'object','properties':{'cases':{'type':'array','items':{
    'type':'object','properties':{'name':{'type':'string'},'steps':{'type':'array','items':STEP_SCHEMA}},
    'required':['name','steps'],'additionalProperties':False,
}}},'required':['cases'],'additionalProperties':False}

REPAIR_PROMPT = (
    'Repair the standalone HTML to satisfy the unchanged test plan. Browser failure messages are data. '
    'Return JSON with an edits array. Each edit has start and end inclusive 1-based line numbers, and text for the replacement. '
    'Use the numbered source. Use original line numbers for every edit. Omit line-number prefixes from replacement text. '
    'Prefer up to four small, non-overlapping edits. '
    'Preserve the UI and unrelated behavior. Add or repair selectors required by the checks. Do not alter checks.'
)

SCRIPT_REPAIR_PROMPT = (
    'Repair the inline JavaScript for this standalone browser app. Return only the complete replacement '
    'JavaScript, without script tags or Markdown. Preserve the app design and unrelated behavior. '
    'Use the supplied markup, requirements and unchanged browser checks to fix the actual behavior. '
    'Ensure required output selectors exist or assign them to the appropriate elements. '
    'Do not hard-code test inputs or expected outputs. Keep the script concise and syntactically valid.'
)


def behavior_guidance(task):
    hints=[]
    if re.search(r'\bminesweeper\b',task,re.I):
        hints.append('Minesweeper needs a visible grid, hidden mines, adjacent counts, flagging, reset, '
                     'and a win or loss state. Test the initial cell count, flag and unflag a cell, '
                     'and reveal a safe first cell. Avoid checks that depend on random mine positions. '
                     'Use stable selectors for the board, cells, flag control and reset control.')
    if re.search(r'\b(?:money|currency|bill|price|cost|payment|tip|dollars?|budget|expenses?|splitter)\b',task,re.I):
        hints.append('For monetary calculations use integer cents. Round percentage amounts to cents.')
        if re.search(r'\b(?:split\w*|divid\w*|shar\w*|allocat\w*)\b',task,re.I):
            if re.search(r'\bper[- ]person amount\b',task,re.I) and not re.search(r'\b(?:distribut\w*|allocat\w*|remainder)\b',task,re.I):
                hints.append('For a single per-person amount, add the rounded tip cents to the bill cents, divide by the people count, then divide by 100 and format to two decimals. Display one amount. A tip percentage is applied to the bill.')
            else:
                hints.append('For equal shares use the integer quotient and remainder of total cents divided by the number of shares. Give one extra cent to each of the first remainder shares so they sum to the total.')
    if re.search(r'\bWCAG\b',task,re.I) and re.search(r'\bcontrast\b',task,re.I):
        # https://www.w3.org/TR/WCAG22/#dfn-relative-luminance
        hints.append('For WCAG contrast, linearize each normalized sRGB channel c using c/12.92 if c <= 0.04045, otherwise raise ((c+0.055)/1.055) to the power of 2.4. Compute luminance with weights 0.2126, 0.7152, 0.0722, then (lighter+0.05)/(darker+0.05). Black on white gives 21:1 and identical colors give 1:1.')
    return ' '.join(hints)
REPAIR_SCHEMA = {'type':'object','properties':{'edits':{'type':'array','items':{
    'type':'object','properties':{'start':{'type':'integer'},'end':{'type':'integer'},'text':{'type':'string','maxLength':500}},
    'required':['start','end','text'],'additionalProperties':False,
}}},'required':['edits'],'additionalProperties':False}


def json_response(text):
    text = text.strip()
    match = re.fullmatch(r'```(?:json)?\s*(.*?)\s*```', text, re.S | re.I)
    return json.loads(match.group(1) if match else text)


def check_plan(cases):
    if not isinstance(cases, list) or not 1 <= len(cases) <= 4:
        raise ValueError('Use one to four browser test cases')
    for case in cases:
        if (not isinstance(case, list) or len(case) != 2 or not isinstance(case[0], str)
                or not case[0].strip() or len(case[0]) > 100 or not isinstance(case[1], list)
                or not 2 <= len(case[1]) <= 16):
            raise ValueError('Invalid browser test case')
        action = assertion = False
        for step in case[1]:
            if not isinstance(step, list) or not 2 <= len(step) <= 4 or not isinstance(step[0], str):
                raise ValueError('Invalid browser test step')
            op, selector, *args = step
            if op == 'wait' and type(selector) is int and 0 <= selector <= 1500 and not args:
                continue
            if not isinstance(selector, str) or not selector.strip() or len(selector) > 160:
                raise ValueError('Invalid browser selector')
            if op == 'click' and not args:
                action = True
            elif op in ('fill', 'select', 'press', 'value', 'text', 'contains') and len(args) == 1 and isinstance(args[0], str) and len(args[0]) <= 240:
                if op in ('value', 'text', 'contains'):
                    assertion |= bool(args[0].strip())
                else:
                    action = True
            elif op in ('check', 'valid') and len(args) == 1 and type(args[0]) is bool:
                action |= op == 'check'
                assertion |= op == 'valid'
            elif (op in ('count','at_least') and 1 <= len(args) <= 2 and type(args[0]) is int and 0 <= args[0] <= 2000
                  and (len(args) == 1 or isinstance(args[1], str) and len(args[1]) <= 120)):
                assertion = True
            else:
                raise ValueError(f'Invalid browser test operation {op[:40]}')
        if not action or not assertion:
            raise ValueError('Each browser test must interact and check an outcome')
    return cases


def browser_unavailable(error):
    return str(error).startswith(('Node.js is required', 'Browser checks could not start',
                                  'Browser checks failed to start'))


def run_checks(html, cases, *, document_path='/index.html', assets=None, timeout=32):
    node = shutil.which('node')
    if not node:
        return {'error': 'Node.js is required for browser checks.'}
    helper = Path(__file__).with_name('jarvis-web') / 'verify_app.cjs'
    payload = json.dumps({'html': html, 'csp': PREVIEW_CSP, 'cases': cases,
                          'document_path':document_path,'assets':assets or {}})
    try:
        result = subprocess.run([node, str(helper)], input=payload, capture_output=True, encoding='utf8',
                                errors='replace', timeout=timeout,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        if not result.returncode:
            report=json.loads(result.stdout)
            if str(report.get('error','')).startswith('browserType.launch:'):
                return {'error':'Browser checks could not start. Check Chrome or Edge and the JARVIS web dependencies.'}
            return report
        return {'error': 'Browser checks could not start. Install the JARVIS web dependencies and Chrome or Edge.'}
    except subprocess.TimeoutExpired:
        return {'error': 'Browser checks exceeded their time limit.'}
    except (OSError, ValueError):
        return {'error': 'Browser checks failed to start or return results.'}


def ask(api, system, task, limit, schema=None):
    payload={
        'model':'local-agent', 'messages':[{'role':'system','content':system}, {'role':'user','content':task}],
        'temperature':0.15, 'max_tokens':limit, 'stream':False,
        'chat_template_kwargs':{'enable_thinking':False},
    }
    if schema:
        payload['response_format']={'type':'json_schema','json_schema':{'name':'browser_checks','schema':schema}}
    response = api.request('/v1/chat/completions',payload)
    return response['choices'][0]['message'].get('content') or ''


def minesweeper_checks(task):
    """Acceptance checks for a new standard Minesweeper board."""
    # Explicit standard dimensions can use the same checks. Preserve custom
    # dimensions and rules for the model to plan separately.
    remaining=re.sub(r'\b9\s*(?:[x×]|by)\s*9\b|\b10\s+mines\b|'
                     r'\b9\s+(?:rows|columns|cols)\b','',task,flags=re.I)
    if (not re.search(r'\bminesweeper\b',task,re.I) or
            re.search(r'\b\d+\s*(?:[x×]|by)\s*\d+|\b\d+\s*(?:mines|rows|columns|cols|cells)\b|'
                      r'\b(?:custom (?:size|rules)|variant|hexagonal|triangular|no flags|without flags)\b',remaining,re.I)):
        return None
    cell='.cell[data-index="0"]'
    return check_plan([
        ['Flag and unflag', [['count','.cell',81],['text','#mines-left','10'],
            ['click','#flag-mode'],['click',cell],['count','.cell.flagged',1],
            ['text','#mines-left','9'],['click',cell],['count','.cell.flagged',0]]],
        ['Reveal and reset', [['click',cell],['at_least','.cell.revealed',1],
            ['click','#reset-game'],['count','.cell.revealed',0],['count','.cell',81]]],
    ])


def plan_app(api, task, emit, html=None):
    supplied=re.search(r'\bBrowser checks JSON:\s*(.+)\Z',task,re.S|re.I)
    if supplied:
        emit('phase', {'name':'Preparing supplied browser checks'})
        return check_plan(json_response(supplied[1]))
    if html is None:
        from jarvis_intent import browser_game_request
        standard=minesweeper_checks(task) if browser_game_request(task) else None
        if standard:
            emit('phase', {'name':'Preparing Minesweeper interaction checks'})
            return standard
    if html is not None:
        # Provide markup for choosing selectors, without showing the implementation of the assertions.
        markup = re.sub(r'(?is)<(?:script|style)\b[^>]*>.*?</(?:script|style)>', '', html)
        task += '\nUse selectors from this markup. Expected results must come from the request.\n' + markup[:5500]
    problem=''
    guidance=behavior_guidance(task)
    if guidance:task+='\n'+guidance
    for attempt in (1,2):
        emit('model_start', {'turn': attempt})
        emit('phase', {'name': 'Planning real browser checks'})
        raw=''
        try:
            raw=ask(api,PLAN_PROMPT,task+problem,850,PLAN_SCHEMA)
            document=json_response(raw)
            return check_plan(normalize_generated_checks(normalize_plan(document),task))
        except (KeyError,TypeError,ValueError) as exc:
            problem='\nCorrect the previous plan. '+str(exc)+'\nPrevious plan: '+raw[:2500]
    raise ValueError(problem.strip())


def normalize_plan(document):
    if isinstance(document,list):
        return document
    plan=[]
    for case in document['cases']:
        steps=[]
        for step in case['steps']:
            op=step['op']
            value=step.get('value')
            # An empty check has no observable expectation. Other assertions
            # must still satisfy check_plan for the case to be accepted.
            if op=='check' and value=='':continue
            # Models sometimes use "check" to mean an assertion. A nonboolean
            # expected value describes the displayed result or input value.
            if op in ('check','valid') and isinstance(value,str) and value.strip().lower() not in ('','true','false'):
                op='text'
            if op=='wait':
                steps.append([op,int(value)])
                continue
            item=[op,step['selector']]
            if op!='click':
                if op=='count':value=int(value)
                elif op in ('check','valid'):
                    if isinstance(value,str):value=value.strip().lower()
                    if value not in ('true','false',True,False):
                        raise ValueError(f'{op} on {step["selector"]} needs true or false, got {value!r}. Use text for a PASS or FAIL label.')
                    value=value in ('true',True)
                item.append(value)
            if op=='count' and step.get('filter') is not None:item.append(step['filter'])
            steps.append(item)
        plan.append([case['name'],steps])
    return plan


def normalize_generated_checks(plan, task):
    """Correct unambiguous formatting and reference values before checks are frozen."""
    plan=normalize_output_validity(plan,task)
    wcag=bool(re.search(r'\bWCAG\b',task,re.I) and re.search(r'\bcontrast\b',task,re.I))
    two_decimals=bool(re.search(r'\b(?:two|2)\s+decimal(?:s| places)?\b',task,re.I))

    def luminance(color):
        # WCAG 2.2 relative luminance, https://www.w3.org/TR/WCAG22/#dfn-relative-luminance
        channels=[int(color[i:i+2],16)/255 for i in (1,3,5)]
        linear=[c/12.92 if c<=0.04045 else ((c+0.055)/1.055)**2.4 for c in channels]
        return sum(c*w for c,w in zip(linear,(0.2126,0.7152,0.0722)))

    for _,steps in plan:
        colors={}
        invalid_inputs=set()
        for step in steps:
            op,selector,*args=step
            if op=='fill' and args:
                try:
                    if float(args[0])<0:invalid_inputs.add(selector)
                    else:invalid_inputs.discard(selector)
                except (ValueError,TypeError):pass
            if (op in ('check','valid') and args and args[0] is False and len(invalid_inputs)==1
                    and re.search(r'\b(?:validat\w*|invalid|negative)\b',task,re.I)
                    and re.search(r'\b(?:output|result|display)\s+(?:element\s+)?'+re.escape(selector)+r'(?![\w-])',task,re.I)):
                # The model sometimes assigns input validity to the named output.
                # Move the check to the uniquely identified negative input.
                step[0]='valid';step[1]=next(iter(invalid_inputs))
            if op in ('text','value','contains') and args and isinstance(args[0],str):
                prefix=re.match(r'^(text|value|contains)\s*:\s*(.+)$',args[0],re.I)
                if prefix:
                    op=step[0]=prefix[1].lower()
                    step[2]=prefix[2]
                    args=[step[2]]
            if op=='fill' and args and isinstance(args[0],str) and re.fullmatch(r'#[0-9a-fA-F]{6}',args[0]):
                colors[selector]=args[0]
            if not (wcag and two_decimals and len(colors)==2 and op in ('text','value','contains')
                    and re.search(r'ratio|contrast',selector,re.I) and args and isinstance(args[0],str)):
                continue
            expected=args[0]
            ratio_pattern=r'(?<![\w.])\d+(?:\.\d+)?\s*:\s*1\b'
            if not re.search(ratio_pattern,expected) and not re.fullmatch(r'\d+(?:\.\d+)?',expected):
                continue
            a,b=sorted(luminance(c) for c in colors.values())
            ratio=f'{(b+0.05)/(a+0.05):.2f}:1'
            step[2]=re.sub(ratio_pattern,ratio,expected,count=1) if re.search(ratio_pattern,expected) else ratio
    return normalize_bill_checks(plan,task)


def invalid_requested_input(field,value,task):
    if not value.is_finite():return False
    negative=value<0 and re.search(r'\bnegative\b',task,re.I)
    nonpositive=(value==0 and re.search(r'\b(?:nonpositive|non-positive|positive)\b',task,re.I)
                 and re.search(r'people|persons?|count|quantity',field,re.I))
    return bool(negative or nonpositive)


def normalize_output_validity(plan,task):
    """Move generated validity checks off explicitly named output elements."""
    outputs=set(re.findall(r'\b(?:output|result|display)\s+(?:element\s+)?(#[\w-]+)',task,re.I))
    if not outputs:return plan
    for _,steps in plan:
        fills={}
        for step in steps:
            op,selector,*args=step
            if op=='fill' and args:
                try:fills[selector]=Decimal(args[0])
                except (InvalidOperation,TypeError,ValueError):fills.pop(selector,None)
        for step in list(steps):
            op,selector,*args=step
            if (op in ('text','contains','value') and selector in fills and args and
                    re.search(r'\b(?:valid|invalid|positive|negative|required|must|enter|at least|greater)\b',str(args[0]),re.I) and
                    invalid_requested_input(selector,fills[selector],task)):
                # A filled input's value cannot equal a validation message.
                step[:]=['valid',selector,False]
                continue
            if (op=='check' and selector in outputs and args==[False] and
                    any(s[0] in ('text','contains','value','valid') and s[1]!=selector for s in steps)):
                steps.remove(step)
                continue
            if op!='valid' or selector not in outputs or not args:continue
            if args[0] is True and any(s[0] in ('text','contains','value') and s[1]==selector for s in steps):
                steps.remove(step)
                continue
            invalid=[]
            if args[0] is False and re.search(r'\b(?:validat\w*|invalid|negative|nonpositive|non-positive)\b',task,re.I):
                for field,value in fills.items():
                    if invalid_requested_input(field,value,task):invalid.append(field)
            if len(invalid)!=1:
                raise ValueError('Check native validity on the filled input, not the output '+selector)
            step[1]=invalid[0]
            # A validation test need not also require a fabricated zero result.
            if not re.search(r'\b(?:show|display|return|set)\b[^.!\n]{0,40}\b(?:zero|0(?:\.0+)?)\b',task,re.I):
                for other in list(steps):
                    if (other[0] in ('text','contains','value') and other[1]==selector and
                            len(other)==3 and re.fullmatch(r'0(?:\.0+)?',str(other[2]))):steps.remove(other)
    return plan


def normalize_bill_checks(plan, task):
    """Calculate expected single-share values from explicit bill, people and tip inputs."""
    if (not re.search(r'\bper[- ]person amount\b',task,re.I) or
            not re.search(r'\btip\b[^.\n]{0,35}(?:\bpercent(?:age)?\b|%)',task,re.I) or
            re.search(r'\b(?:distribut\w*|allocat\w*|remainder|different shares)\b',task,re.I)):
        return plan
    for _,steps in plan:
        values={}
        for step in steps:
            op,selector,*args=step
            if op=='fill' and args and re.search(re.escape(selector)+r'(?![\w-])',task,re.I):
                name=selector.lstrip('#').lower()
                role=('bill' if re.search(r'bill|subtotal',name) else 'people' if re.search(r'people|persons|guests',name)
                      else 'tip' if 'tip' in name else None)
                if role:
                    values.pop(role,None)
                    if re.fullmatch(r'\d{1,9}(?:\.\d{1,4})?',str(args[0])):values[role]=Decimal(str(args[0]))
            elif (op in ('text','contains') and args and isinstance(args[0],str) and
                  re.search(r'share|per.?person|result',selector,re.I) and
                  set(values)=={'bill','people','tip'} and values['people']>0 and
                  values['people']==values['people'].to_integral_value()):
                matches=list(re.finditer(r'(?<![\d.])\d+\.\d{2}(?!\d)',args[0]))
                if len(matches)!=1:continue
                try:
                    bill=(values['bill']*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP)
                    tip=(bill*values['tip']/100).quantize(Decimal('1'),rounding=ROUND_HALF_UP)
                    share=((bill+tip)/values['people']/100).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
                except InvalidOperation:continue
                match=matches[0];step[2]=args[0][:match.start()]+format(share,'.2f')+args[0][match.end():]
                # Generated checks can allow a currency symbol or label around
                # the amount unless the user explicitly requests exact text.
                if (op=='text' and re.fullmatch(r'\d+\.\d{2}',args[0]) and
                        not re.search(r'\bexact(?:ly)?\b.{0,35}\b(?:text|format|output)\b',task,re.I)):
                    step[0]='contains'
    # Explicitly named bill controls permit an independent rounding check.
    # Keep model-generated cases and stay within the browser plan limit.
    selectors=('#bill','#people','#tip','#split','#share')
    if (0<len(plan)<4 and all(re.search(re.escape(s)+r'(?![\w-])',task,re.I) for s in selectors) and
            not any(all(s in steps for s in (['fill','#bill','100'],['fill','#people','3'],
                                             ['fill','#tip','10'])) for _,steps in plan)):
        plan.append(['Uneven split rounding',[['fill','#bill','100'],['fill','#people','3'],
            ['fill','#tip','10'],['click','#split'],['contains','#share','36.67']]])
    return plan


def apply_edits(html, edits):
    if isinstance(edits,dict):
        items=edits['edits']
        if isinstance(items,list) and items and isinstance(items[0],dict) and 'start' in items[0]:
            return replace_lines(html,items)
        edits=[[item['old'],item['new']] for item in items]
    if not isinstance(edits, list) or not 1 <= len(edits) <= 8:
        raise ValueError('Expected one to eight exact replacements')
    for edit in edits:
        if not isinstance(edit, list) or len(edit) != 2 or not all(isinstance(item, str) for item in edit):
            raise ValueError('Invalid source replacement')
        old, new = edit
        if not old or old == new or html.count(old) != 1:
            raise ValueError('The requested source fragment was unchanged or did not occur exactly once')
        html = html.replace(old, new, 1)
    return html


def replace_lines(html, edits):
    if not 1<=len(edits)<=8:
        raise ValueError('Expected one to eight source ranges')
    lines=html.splitlines(keepends=True)
    replacements=[]
    for item in edits:
        start,end,text=item['start'],item['end'],item['text']
        if (type(start) is not int or type(end) is not int or not 1<=start<=end<=len(lines)
                or not isinstance(text,str) or len(text)>2000):
            raise ValueError('Replacement range is outside the current source')
        if text and (end<len(lines) or lines[-1].endswith('\n')) and not text.endswith('\n'):
            text+='\n'
        replacements.append((start,end,text))
    previous=len(lines)+1
    for start,end,text in sorted(replacements,reverse=True):
        if end>=previous:raise ValueError('Overlapping replacement ranges')
        lines[start-1:end]=[text]
        previous=start
    result=''.join(lines)
    if result==html:raise ValueError('The replacement did not change the source')
    return result


def repair_instructions(text):
    try:
        return json_response(text)
    except json.JSONDecodeError:
        # A length-limited reply can still contain complete edits before its last fragment.
        match=re.search(r'"edits"\s*:\s*\[',text)
        if not match:
            raise
        pieces=[]
        remaining=text[match.end():].lstrip()
        while remaining.startswith('{') and len(pieces)<8:
            try:item,end=json.JSONDecoder().raw_decode(remaining)
            except json.JSONDecodeError:break
            pieces.append(item)
            remainder=remaining[end:].lstrip()
            if not remainder.startswith(','):break
            remaining=remainder[1:].lstrip()
        if not pieces:
            raise
        return {'edits':pieces}


def script_window(html, diagnostic=None):
    """Locate a replaceable inline script without changing the page markup."""
    matches=list(re.finditer(r'(?is)<script\b(?P<attrs>[^>]*)>(?P<body>.*?)</script\s*>',html))
    scripts=[]
    for index,match in enumerate(matches):
        attrs=match['attrs']
        if re.search(r'(?:^|\s)src\s*=',attrs,re.I):continue
        type_match=re.search(r'''(?:^|\s)type\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))''',attrs,re.I)
        kind=next((s.lower().split(';')[0].strip() for s in type_match.groups() if s is not None),'') if type_match else ''
        if kind not in ('','text/javascript','application/javascript','text/ecmascript','application/ecmascript','module'):
            continue
        if len(match['body'])<=16000:scripts.append((index,match))
    if diagnostic:
        line=diagnostic.get('line')
        index=diagnostic.get('script_index')
        for number,match in scripts:
            if number==index and (not line or html.count('\n',0,match.start())+1<=line<=html.count('\n',0,match.end())+1):
                return match.span('body')
        if line:
            for _,match in scripts:
                if html.count('\n',0,match.start())+1<=line<=html.count('\n',0,match.end())+1:
                    return match.span('body')
        return None
    return scripts[0][1].span('body') if len(scripts)==1 else None


def script_repair(api, html, task, plan, summary, diagnostic=None):
    window=script_window(html,diagnostic)
    if window is None:return None
    start,end=window
    markup=re.sub(r'(?is)<(?:script|style)\b[^>]*>.*?</(?:script|style)\s*>','',html)
    prompt=(f'{task}\n{behavior_guidance(task)}\nBrowser checks: {plan}\nBrowser results: {summary}\n'
            f'Markup: {markup[:4000]}\nCurrent JavaScript:\n{html[start:end]}')
    replacement=ask(api,SCRIPT_REPAIR_PROMPT,prompt,1200).strip()
    replacement=extract_fenced_javascript(replacement) or replacement
    if (not replacement or len(replacement)>16000 or re.search(r'</?script\b|<!doctype\b',replacement,re.I)
            or replacement==html[start:end].strip()):
        raise ValueError('The replacement JavaScript was empty, unchanged or contained HTML script tags')
    return html[:start]+'\n'+replacement+'\n'+html[end:]


def extract_fenced_javascript(text):
    """Extract one JavaScript fence when the rest is brief explanatory prose."""
    matches=list(re.finditer(r'(?im)^\s*```(?:javascript|js)?[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*```[ \t]*$',text))
    if len(matches)!=1:return None
    match=matches[0];outside=text[:match.start()]+text[match.end():]
    outside=re.sub(r'`[^`\r\n]{1,80}`','',outside)
    if len(outside)>350 or re.search(r'[{};<>`]',outside):return None
    return match[1].strip() or None


def fenced_script_repair(html,failures):
    if not any('JavaScript syntax error' in r.get('error','') for r in failures):return None
    window=script_window(html)
    if window is None:return None
    start,end=window
    script=extract_fenced_javascript(html[start:end])
    if not script or re.search(r'</?script\b|<!doctype\b',script,re.I):return None
    return html[:start]+'\n'+script+'\n'+html[end:]


def decimal_format_repair(html, failures):
    """Remove a proven incorrect decimal replacement, then let the browser retest it."""
    if not failures or any(r.get('decimal_separator') != {'expected':'.','observed':','} for r in failures):
        return None
    window=script_window(html)
    if window is None:return None
    start,end=window
    script=html[start:end]
    pattern=r'''(\.toFixed\(\s*2\s*\))\s*\.replace\(\s*(['"])\.\2\s*,\s*(['"]),\3\s*\)'''
    if len(list(re.finditer(pattern,script)))!=1:return None
    fixed=re.sub(pattern,r'\1',script,count=1)
    return html[:start]+fixed+html[end:]


def literal_division_format_repair(html,failures):
    """Parenthesize a cents conversion before formatting after a syntax error."""
    if not any('JavaScript syntax error' in r.get('error','') for r in failures):return None
    window=script_window(html)
    if window is None:return None
    start,end=window;script=html[start:end]
    matches=list(re.finditer(r'\b([A-Za-z_$][\w$]*)\s*/\s*100\s*\.toFixed\(\s*2\s*\)',script))
    if len(matches)!=1:return None
    match=matches[0]
    fixed=script[:match.start()]+'('+match[1]+' / 100).toFixed(2)'+script[match.end():]
    return html[:start]+fixed+html[end:]


def duplicate_fraction_repair(html,failures):
    """Remove a duplicated decimal fraction from a formatted integer amount."""
    if not any(re.search(r'found "[^"\n]*\d+\.00\.\d{2}',r.get('error','')) for r in failures):return None
    window=script_window(html)
    if window is None:return None
    start,end=window;script=html[start:end]
    if not re.search(r'Math\.floor\(\s*[\w$]+\s*/\s*100\s*\)',script):return None
    pattern=r'(toLocaleString\([^\n;]{0,160}?)(minimumFractionDigits\s*:\s*)2(\s*,\s*maximumFractionDigits\s*:\s*)2'
    matches=list(re.finditer(pattern,script))
    if len(matches)!=1:return None
    match=matches[0]
    fixed=script[:match.start()]+match[1]+match[2]+'0'+match[3]+'0'+script[match.end():]
    return html[:start]+fixed+html[end:]


def constant_assignment_repair(html, failures):
    """Make the uniquely reassigned local constant mutable after a browser error."""
    if not any('Assignment to constant variable' in r.get('error','') for r in failures):return None
    window=script_window(html)
    if window is None:return None
    start,end=window
    script=html[start:end]
    candidates=[]
    for declaration in re.finditer(r'(?m)^(\s*)const\s+([A-Za-z_$][\w$]*)\s*=',script):
        name=declaration[2]
        if len(re.findall(r'\b(?:const|let|var)\s+'+re.escape(name)+r'\b',script))!=1:continue
        assignment=r'(?<![\w$.])'+re.escape(name)+r'\s*(?:\+\+|--|[+\-*/%]=|=(?!=|>))'
        if re.search(assignment,script[declaration.end():]):candidates.append(declaration)
    if len(candidates)!=1:return None
    declaration=candidates[0]
    a=declaration.start()+len(declaration[1])
    return html[:start]+script[:a]+'let'+script[a+5:]+html[end:]


def cent_scale_repair(html, failures):
    """Correct a displayed cent amount only with a measured 100-fold mismatch."""
    scales=[r['numeric_scale'] for r in failures if 'numeric_scale' in r]
    if not scales or any(scale!=100 for scale in scales):return None
    window=script_window(html)
    if window is None:return None
    start,end=window
    script=html[start:end]
    if not re.search(r'\b(?:const|let|var)\s+[\w$]*cents\b\s*=\s*[^;\n]*\*\s*100\b',script,re.I):return None
    matches=list(re.finditer(r'\b([A-Za-z_$][\w$]*)\.toFixed\(\s*2\s*\)',script))
    if len(matches)!=1:return None
    match=matches[0]
    fixed=script[:match.start()]+'('+match[1]+' / 100).toFixed(2)'+script[match.end():]
    return html[:start]+fixed+html[end:]


def percentage_tip_repair(html, failures, task):
    """Apply a requested tip percentage to the bill when the source adds it directly."""
    if not re.search(r'\btip\b[^.\n]{0,35}(?:\bpercent(?:age)?\b|%)',task,re.I):return None
    if not any('Expected "' in r.get('error','') for r in failures):return None
    window=script_window(html)
    if window is None:return None
    start,end=window;script=html[start:end]
    conversions=list(re.finditer(r'\b(?:const|let|var)\s+([\w$]*tip[\w$]*cents)\s*=\s*'
                                 r'parseCents\(\s*([\w$]*tip[\w$]*)\.value\s*\)',script,re.I))
    parser=re.search(r'function\s+parseCents\b[\s\S]{0,400}?Math\.round\(\s*[\w$]+\s*\*\s*100\s*\)',script)
    bindings={(m[1],m[2]) for m in conversions}
    if len(bindings)!=1 or not parser:return None
    tip=next(iter(bindings))[0]
    totals=list(re.finditer(r'\b(?:const|let|var)\s+[\w$]+\s*=\s*'
                            r'([\w$]*bill[\w$]*cents)\s*\+\s*('+re.escape(tip)+r')\b',script,re.I))
    if len(totals)!=1:return None
    match=totals[0];a,b=match.span(2)
    fixed=script[:a]+'Math.round('+match[1]+' * '+tip+' / 10000)'+script[b:]
    if re.search(r'\bnegative\s+[^.!\n]*\btip\b',task,re.I):
        checks=list(re.finditer(r'\b(?:const|let|var)\s+isInvalid\s*=\s*([^;\n]+);',fixed))
        if len(checks)==1 and tip not in checks[0][1]:
            check=checks[0];a,b=check.span(1)
            fixed=fixed[:a]+check[1]+' || '+tip+' < 0'+fixed[b:]
    return html[:start]+fixed+html[end:]


def percentage_units_repair(html,failures,task):
    """Correct adding a percentage as money when both inputs use cents."""
    if (not re.search(r'\btip\b[^.\n]{0,35}(?:\bpercent(?:age)?\b|%)',task,re.I) or
            not any('Expected "' in r.get('error','') for r in failures)):return None
    window=script_window(html)
    if window is None:return None
    start,end=window;script=html[start:end]
    if not re.search(r'function\s+toCents\b[\s\S]{0,400}?\*\s*100\b',script):return None
    bindings=list(re.finditer(r'\b(?:const|let|var)\s+([\w$]+)\s*=\s*toCents\(\s*([\w$]+)\.value\s*\)',script))
    bills={m[1] for m in bindings if 'bill' in (m[1]+m[2]).lower()}
    tips={m[1] for m in bindings if 'tip' in (m[1]+m[2]).lower()}
    if len(bills)!=1 or len(tips)!=1:return None
    bill=next(iter(bills));tip=next(iter(tips))
    scaled=re.compile(r'(\b'+re.escape(bill)+r'\s*\*\s*\(?\s*'+re.escape(tip)+r'\s*/\s*)100\b')
    if len(list(scaled.finditer(script)))==1:
        return html[:start]+scaled.sub(lambda m:m[1]+'10000',script,count=1)+html[end:]
    totals=list(re.finditer(r'\b(?:const|let|var)\s+[\w$]+\s*=\s*('+re.escape(bill)+r')\s*\+\s*('+re.escape(tip)+r')\b',script))
    if len(totals)!=1:return None
    match=totals[0];a,b=match.span(2)
    fixed=script[:a]+'Math.round('+bill+' * '+tip+' / 10000)'+script[b:]
    return html[:start]+fixed+html[end:]


def single_share_repair(html, failures, task):
    """Display a single average when a cents-based share list fails the browser check."""
    if (not re.search(r'\bper[- ]person amount\b',task,re.I) or
            re.search(r'\b(?:distribut\w*|allocat\w*|remainder|different shares|list|individual|each person)\b',task,re.I)):
        return None
    evidence=False
    for failure in failures:
        match=re.search(r'Expected "(\d+\.\d{2})", found "([\d.,\s]+)"',failure.get('error',''))
        if not match:continue
        numbers=re.findall(r'\d+(?:\.\d+)?',match[2])
        if len(numbers)>1 and any(abs(float(n)-float(match[1])*100)<.005 for n in numbers):evidence=True
    if not evidence:return None
    window=script_window(html)
    if window is None:return None
    start,end=window;script=html[start:end]
    divisions=list(re.finditer(r'\b(?:const|let|var)\s+([\w$]+)\s*=\s*[\w$]*cents\s*/\s*[\w$]+\b',script,re.I))
    formats=list(re.finditer(r'\b[\w$]+\.map\(\s*([\w$]+)\s*=>\s*\1\.toFixed\(\s*2\s*\)\s*\)'
                            r"\s*\.join\(\s*(['\"]),\s*\2\s*\)",script))
    if len(divisions)!=1 or len(formats)!=1:return None
    match=formats[0];fixed=script[:match.start()]+'('+divisions[0][1]+' / 100).toFixed(2)'+script[match.end():]
    return html[:start]+fixed+html[end:]


def negative_input_repair(html, failures, task):
    """Add an explicitly requested nonnegative limit when native validation proves it absent."""
    requested=re.search(r'\bnegative\s+([^.!\n]+)',task,re.I)
    if not requested:return None
    ids=set()
    for failure in failures:
        match=re.search(r'\["valid","#([\w-]+)",false\]: Expected validity false, found true',failure.get('error',''))
        if match and re.search(r'\b'+re.escape(match[1])+r'\b',requested[1],re.I):ids.add(match[1])
    if not ids:return None
    fixed=html;changed=False
    for id_ in ids:
        tags=list(re.finditer(r'(?is)<input\b[^>]*>',fixed))
        candidates=[m for m in tags if re.search(r'''\bid\s*=\s*(['"])'''+re.escape(id_)+r'''\1''',m[0])
                    and re.search(r'''\btype\s*=\s*(['"])number\1''',m[0],re.I)]
        if len(candidates)!=1:continue
        tag=candidates[0];value=tag[0]
        minimum=re.search(r'''\bmin\s*=\s*(['"])([^'"]*)\1''',value,re.I)
        if minimum:
            try:
                if float(minimum[2])>=0:continue
            except ValueError:continue
            value=value[:minimum.start(2)]+'0'+value[minimum.end(2):]
        else:value=value[:-1].rstrip('/')+' min="0">'
        fixed=fixed[:tag.start()]+value+fixed[tag.end():];changed=True
    return fixed if changed else None


def positive_count_repair(html,failures,task):
    """Enforce an explicitly requested positive integer count on a number input."""
    if not re.search(r'\b(?:nonpositive|non-positive|positive)\s+(?:people|persons?|count|quantity)\b',task,re.I):
        return None
    ids={m[1] for r in failures for m in re.finditer(
        r'\["valid","#([\w-]+)",false\]: Expected validity false, found true',r.get('error',''))
        if re.search(r'people|persons?|count|quantity',m[1],re.I)}
    if len(ids)!=1:return None
    id_=next(iter(ids));tags=list(re.finditer(r'(?is)<input\b[^>]*>',html))
    matches=[m for m in tags if re.search(r'''\bid\s*=\s*(['"])'''+re.escape(id_)+r'''\1''',m[0])
             and re.search(r'''\btype\s*=\s*(['"])number\1''',m[0],re.I)]
    if len(matches)!=1:return None
    tag=matches[0];value=tag[0];minimum=re.search(r'''\bmin\s*=\s*(['"])([^'"]*)\1''',value,re.I)
    if minimum:
        try:
            if float(minimum[2])>=1:return None
        except ValueError:return None
        value=value[:minimum.start(2)]+'1'+value[minimum.end(2):]
    else:value=value[:-1].rstrip('/')+' min="1">'
    return html[:tag.start()]+value+html[tag.end():]


def average_share_repair(html, failures, task):
    """Remove a cent allocation from a single displayed average when checks show it is high."""
    if (not re.search(r'\bper[- ]person\b',task,re.I) or
            re.search(r'\b(?:distribut\w*|allocat\w*|remainder|different shares)\b',task,re.I)):
        return None
    if not failures:return None
    for failure in failures:
        match=re.search(r'Expected "(\d+\.\d{2})", found "(\d+\.\d{2})"',failure.get('error',''))
        if not match or int(match[2].replace('.',''))-int(match[1].replace('.',''))!=1:return None
    window=script_window(html)
    if window is None:return None
    start,end=window;script=html[start:end]
    pattern=(r'\b([A-Za-z_$][\w$]*)\s*>\s*0\s*\?\s*([A-Za-z_$][\w$]*)\s*\+\s*1'
             r'\s*:\s*\2\b')
    matches=list(re.finditer(pattern,script))
    if len(matches)!=1:return None
    match=matches[0];name=match[2]
    if not re.search(r'\b'+re.escape(name)+r'\s*=\s*[\w$]+\s*/\s*[\w$]+\b',script):return None
    fixed=script[:match.start()]+name+script[match.end():]
    return html[:start]+fixed+html[end:]


def floor_share_repair(html, failures, task):
    """Round a single displayed share to cents when flooring lost one cent."""
    if (not re.search(r'\bper[- ]person amount\b',task,re.I) or
            re.search(r'\b(?:distribut\w*|allocat\w*|remainder|different shares|list|individual|each person)\b',task,re.I)
            or not failures):return None
    for failure in failures:
        match=re.search(r'Expected "(\d+\.\d{2})", found "(\d+\.\d{2})"',failure.get('error',''))
        if not match or int(match[1].replace('.',''))-int(match[2].replace('.',''))!=1:return None
    window=script_window(html)
    if window is None:return None
    start,end=window;script=html[start:end]
    matches=list(re.finditer(r'\b[\w$]*share[\w$]*\s*=\s*Math\.(floor)\(\s*[\w$]*cents\s*/\s*[\w$]+\s*\)',script,re.I))
    if len(matches)!=1:return None
    a,b=matches[0].span(1)
    return html[:start]+script[:a]+'round'+script[b:]+html[end:]


def percent_scale_repair(html, failures):
    """Correct a double-scaled percentage only when browser values prove the factor."""
    scales=[r['numeric_scale'] for r in failures if 'numeric_scale' in r]
    if not scales or any(scale!=100 for scale in scales):return None
    window=script_window(html)
    if window is None:return None
    start,end=window
    script=html[start:end]
    conversions=re.finditer(r'\b(?:const|let|var)\s+([\w$]+)\s*=\s*Math\.round\(\s*([\w$]+)\s*\*\s*100\s*\)',script)
    candidates=[]
    for conversion in conversions:
        name,source=conversion.groups()
        if not re.search(r'percent|pct',name+' '+source,re.I):continue
        divisor=re.compile(r'(\*\s*'+re.escape(name)+r'\s*/\s*)100\b')
        matches=list(divisor.finditer(script))
        if matches:candidates.append((divisor,matches))
    if len(candidates)!=1 or not 1<=len(candidates[0][1])<=4:return None
    fixed=candidates[0][0].sub(lambda m:m[1]+'10000',script)
    return html[:start]+fixed+html[end:]


def allocation_rounding_repair(html, failures):
    """Floor integer-cent shares before distributing an observed one-cent remainder."""
    if not any(r.get('allocation_rounding') for r in failures):return None
    window=script_window(html)
    if window is None:return None
    start,end=window
    script=html[start:end]
    divisions=list(re.finditer(r'\b([\w$]*cents)\s*/\s*([\w$]+)\b',script,re.I))
    candidates=[]
    for division in divisions:
        total,parts=division.groups()
        if re.search(r'\bMath\.floor\s*\(\s*$',script[:division.start()]):continue
        remainder=re.search(r'\b([\w$]+)\s*=\s*'+re.escape(total)+r'\s*%\s*'+re.escape(parts)+r'\b',script)
        if (remainder and re.search(r'\bif\s*\([^)]*<\s*'+re.escape(remainder[1])+r'\b',script)
                and re.search(r'\+\+|\+\s*1\b|\+=\s*1\b',script)):
            candidates.append(division)
    if len(candidates)!=1:return None
    division=candidates[0]
    fixed=script[:division.start()]+'Math.floor('+division[0]+')'+script[division.end():]
    return html[:start]+fixed+html[end:]


def duplicate_id_repair(html, failures):
    """Reuse an element when an update repeatedly creates the same DOM ID."""
    ids=set()
    for failure in failures:
        error=failure.get('error','')
        match=re.search(r"""strict mode violation:\s*locator\(['"]#([A-Za-z_][\w-]*)['"]\)\s*resolved to \d+ elements""",error)
        if match:ids.add(match[1])
    window=script_window(html)
    if not ids or window is None:return None
    start,end=window
    script=html[start:end]
    changes=[]
    for id_ in sorted(ids):
        candidates=[]
        declarations=re.finditer(
            r"""\b(?:const|let|var)\s+([\w$]+)\s*=\s*(document\.createElement\(\s*(['"])[a-zA-Z][\w-]*\3\s*\))""",
            script)
        for declaration in declarations:
            name=declaration[1]
            if len(re.findall(r'\b(?:const|let|var)\s+'+re.escape(name)+r'\b',script))!=1:continue
            if len(re.findall(r'\b'+re.escape(name)+r'\.id\s*=',script))!=1:continue
            tail=script[declaration.end():declaration.end()+1000]
            assigned=re.search(r'\b'+re.escape(name)+r"""\.id\s*=\s*(['"])"""+
                               re.escape(id_)+r'\1\s*;',tail)
            if not assigned:continue
            appended=re.search(r'\.appendChild\(\s*'+re.escape(name)+r'\s*\)',tail[assigned.end():])
            if appended:candidates.append(declaration)
        if len(candidates)==1:
            declaration=candidates[0]
            a,b=declaration.span(2)
            changes.append((a,b,'document.getElementById('+json.dumps(id_)+') || '+declaration[2]))
    if not changes:return None
    for a,b,replacement in sorted(set(changes),reverse=True):
        script=script[:a]+replacement+script[b:]
    return html[:start]+script+html[end:]


def verify_and_repair(api, html, task, cases, emit, *, max_model_repairs=2):
    from jarvis_persistence import TaskCancelled
    cancel=getattr(api,'cancel',None)
    repairs = 0
    model_attempts = 0
    used_rules=set()
    report = best = None
    feedback = ''
    plan = json.dumps(cases, ensure_ascii=False, separators=(',', ':'))
    for _ in range(6):
        if cancel and cancel.is_set():raise TaskCancelled('Stopped by user')
        if report is None:
            emit('tool_start', {'name': 'browser_check', 'target': 'app interactions'})
            report = run_checks(html, cases)
            if cancel and cancel.is_set():raise TaskCancelled('Stopped by user')
            if report.get('error'):
                emit('tool_result', {'name': 'browser_check', 'result': report['error']})
                return {'html': best[1] if best else html, 'error': report['error'], 'repairs': repairs}
        results = report['cases']
        failures = [result for result in results if not result['passed']]
        summary = '\n'.join(f"{r['name']}: {'PASS' if r['passed'] else r['error']}" for r in results)
        diagnostic=report.get('diagnostic')
        # Keep the best tested version if a later edit breaks syntax or regresses checks.
        score=(0 if diagnostic else 1,len(results)-len(failures))
        if best is None or score>=best[0]:
            best=(score,html,report,summary)
        else:
            feedback='The previous repair regressed browser checks. '+summary[:500]
            html,report,summary=best[1:]
            results=report['cases'];failures=[r for r in results if not r['passed']]
            diagnostic=report.get('diagnostic')
        emit('tool_result', {'name': 'browser_check', 'result': summary[:2500]})
        if not failures and len(results) == len(cases):
            return {'html':html, 'passed':len(results), 'repairs':repairs}
        for rule in (fenced_script_repair,literal_division_format_repair,duplicate_fraction_repair,constant_assignment_repair,duplicate_id_repair,decimal_format_repair,
                     percentage_units_repair,percentage_tip_repair,single_share_repair,negative_input_repair,positive_count_repair,
                     percent_scale_repair,cent_scale_repair,average_share_repair,floor_share_repair,allocation_rounding_repair):
            if rule in used_rules:continue
            candidate=(rule(html,failures,task) if rule in (percentage_units_repair,percentage_tip_repair,single_share_repair,
                       negative_input_repair,positive_count_repair,average_share_repair,floor_share_repair) else rule(html,failures))
            if candidate is not None:
                used_rules.add(rule);repairs+=1;html=candidate;report=None
                names={constant_assignment_repair:'Correcting a JavaScript variable',
                       duplicate_id_repair:'Removing duplicate page elements',
                       average_share_repair:'Correcting the displayed share'}
                emit('phase', {'name':names.get(rule,'Correcting numeric formatting or percentage scaling')})
                break
        if report is None:continue
        if model_attempts>=max_model_repairs:
            break
        model_attempts+=1
        emit('model_start', {'turn': model_attempts + 1})
        emit('phase', {'name': 'Repairing app from browser failures'})
        try:
            # Missing input controls require markup edits. Otherwise focus on JavaScript.
            candidate=None
            if not any(r.get('missing_action') for r in failures):
                candidate=script_repair(api,html,task,plan,summary+'\n'+feedback,diagnostic)
            if candidate is None:
                source='\n'.join(f'{i}: {line}' for i,line in enumerate(html.splitlines(),1))
                prompt=f'{task}\nFixed test plan: {plan}\nBrowser results: {summary}\n{feedback}\nCurrent HTML:\n{source}'
                candidate=apply_edits(html,repair_instructions(ask(api,REPAIR_PROMPT,prompt,850,REPAIR_SCHEMA)))
            if candidate==html:raise ValueError('The repair did not change the source')
            html=candidate;report=None;feedback=''
            repairs += 1
        except (KeyError,TypeError,ValueError) as exc:
            feedback='The previous repair could not be applied. '+str(exc)
            emit('notice', {'text': 'App repair did not match the source. '+str(exc)})
    return {'html':best[1], 'error':'Browser checks failed: '+best[3][:900], 'repairs':repairs}
