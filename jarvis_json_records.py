"""Filter, project and sort explicitly supplied JSON records when instructions are precise."""
from decimal import Decimal
import json
import re

from jarvis_json_contract import read_json

FIELD=r'[A-Za-z_][A-Za-z0-9_]{0,63}'
FIELDS=rf'{FIELD}(?:,\s*{FIELD}){{0,5}}(?:\s+and\s+{FIELD})?'


def scalar(value):
    return value is None or type(value) in (str,int,bool,Decimal)


def encode_scalar(value):
    if type(value) is Decimal:return str(value)
    return json.dumps(value,separators=(',',':'))


def answer(task):
    if not isinstance(task,str) or len(task)>20000:return None
    flags=re.I|re.S
    first=re.fullmatch(
        rf'\s*Filter active records and sort by ({FIELD}) (ascending|descending),\s*then '
        rf'({FIELD}) (ascending|descending) for ties\.\s*Return only a JSON array of objects '
        rf'containing ({FIELDS})\.\s*Records\s+(\[.*\])\.?\s*',task,flags)
    if first:
        primary,direction,secondary,tie_direction,fields,raw=first.groups()
    else:
        second=re.fullmatch(
            rf'\s*Return only JSON, an array of ({FIELDS}) objects for active records,\s*'
            rf'highest ({FIELD}) first, ties by ascending ({FIELD})\.\s*Records\s+(\[.*\])\.?\s*',task,flags)
        if not second:return None
        fields,primary,secondary,raw=second.groups()
        direction,tie_direction='descending','ascending'
    names=re.split(r'\s*,\s*|\s+and\s+',fields,flags=re.I)
    if len(set(names))!=len(names):return None
    try:
        records=read_json(raw,precise=True)
        if not isinstance(records,list) or len(records)>500:return None
        if any(not isinstance(row,dict) or type(row.get('active')) is not bool for row in records):return None
        selected=[row for row in records if row['active']]
        if any(any(k not in row or not scalar(row[k]) for k in set(names+[primary,secondary]))
               for row in selected):return None
        for key in (primary,secondary):
            values=[row[key] for row in selected]
            if not (all(type(v) is str for v in values) or
                    all(type(v) in (int,Decimal) for v in values)):
                return None
        selected.sort(key=lambda row:row[secondary],reverse=tie_direction.lower()=='descending')
        selected.sort(key=lambda row:row[primary],reverse=direction.lower()=='descending')
        objects=['{'+','.join(json.dumps(k)+':'+encode_scalar(row[k]) for k in names)+'}' for row in selected]
        return {'status':'verified','answer':'['+','.join(objects)+']','schema_checked':True}
    except (ValueError,TypeError,RecursionError):
        return None
