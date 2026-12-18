"""Presentation rules for assistant prose."""
import re

# Preserve fenced code and ordinary text in all languages.
EMOJI=re.compile(
    r'[0-9#*]\ufe0f?\u20e3|[\U0001f1e6-\U0001f1ff]{2}|'
    r'[\U0001f300-\U0001faff\u2600-\u27bf](?:\ufe0f|[\U0001f3fb-\U0001f3ff])?'
    r'(?:\u200d[\U0001f300-\U0001faff\u2600-\u27bf](?:\ufe0f|[\U0001f3fb-\U0001f3ff])?)*'
    r'|[\u2190-\u25ff]\ufe0f')


def plain_response(text):
    parts=re.split(r'(```[\s\S]*?```)',str(text))
    for i in range(0,len(parts),2):
        parts[i]=EMOJI.sub('',parts[i]).replace('\ufe0f','').replace('\u200d','')
        parts[i]=re.sub(r'[ \t]+(?=\n|$)','',parts[i])
    return ''.join(parts).strip()
