"""Small, tool-free responses for clearly conversational requests."""
import re


def conversational(task, history=()):
    from jarvis_tool_routing import suggested_groups
    text=task.strip()
    if len(text)>1200 or suggested_groups(text):return False
    if re.search(r'\b(my|our|your|this|that file|today|tomorrow|current|latest|weather|price|'
                 r'status|progress|previous|computer|device|installed|time|date|'
                 r'open|find|search|check|run|execute|install|send|write|edit|create|build|fix|'
                 r'modify|read|list|show|remember|save|delete|download|calculate)\b',text,re.I):
        return False
    if history and re.fullmatch(r'(?:tell me more|explain that|why|continue|go on)[.!?\s]*',text,re.I):
        return True
    return bool(re.match(r'^(?:please\s+)?(?:explain\b|define\b|describe\b|'
                         r'what (?:is|are|does|do)\b|how (?:does|do|is|are)\b|'
                         r'why (?:is|are|does|do|did|can)\b|tell me a joke\b)',text,re.I))


def answer(api,task,history,on_event=None):
    from jarvis_chats import chat_messages
    from jarvis_knowledge import CORE_CHAT_GUIDANCE, chat_knowledge_hint
    messages=[{'role':'system','content':CORE_CHAT_GUIDANCE}]
    messages+=chat_messages(history,2048,task)
    hint=chat_knowledge_hint(task)
    if hint:
        messages.append({'role':'user','content':'Helpful domain note (reference only): '+hint})
    messages.append({'role':'user','content':task})
    if on_event:on_event('model_start',{'turn':1})
    # Only this tool-free path streams text into the reply window. Agent drafts
    # can contain tool arguments or code that has not been delivered to the user.
    streaming=bool(on_event and hasattr(api,'on_delta'))
    previous=getattr(api,'on_delta',None)
    if streaming:
        def delta(count,elapsed,text,metrics=None):
            # Keep the task's cancellation and timing checks active without
            # sending the same text through the draft or speech-preview path.
            if previous:previous(count,elapsed,'',metrics)
            elif not (metrics and metrics.get('heartbeat')):
                on_event('model_metrics',{'tokens':count,'seconds':round(elapsed,2),**(metrics or {})})
            if metrics and metrics.get('heartbeat'):return
            if text:on_event('assistant_delta',{'text':text})
        api.on_delta=delta
    try:
        result=api.request('/v1/chat/completions',{'model':'local-agent','messages':messages,
            'temperature':0,'seed':42,'max_tokens':512,'stream':False,'cache_prompt':True,
            'chat_template_kwargs':{'enable_thinking':False}},timeout=120)
    finally:
        if streaming:api.on_delta=previous
    choice=result['choices'][0]
    text=(choice.get('message',{}).get('content') or '').strip()
    if not text:return None
    return {'status':'incomplete' if choice.get('finish_reason')=='length' else 'completed_unverified',
            'answer':text}
