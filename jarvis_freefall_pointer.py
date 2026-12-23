"""Handle explicit, mouse-only Freefall requests without a model round trip."""
import math
import re


def pointer_request(text):
    """Recognize complete movement requests. Leave clicks and named targets to the planner."""
    phrase=str(text).strip().lower().strip(' .!?')
    prefix=r'(?:(?:hey\s+)?jarvis[\s,]+|(?:free\s*fall|freeful)[\s,]+|(?:please|uh|um|could you|can you|would you)[\s,]+)'
    while True:
        cleaned=re.sub('^'+prefix,'',phrase,count=1)
        if cleaned==phrase:break
        phrase=cleaned.strip()
    phrase=re.sub(r'\s+please$','',phrase).strip()
    mouse=r'(?:(?:the|my|your)\s+)?(?:mouse(?: pointer)?|cursor|pointer)'
    if (re.fullmatch(r'(?:move|wiggle)\s+'+mouse+r'(?:\s+(?:around(?: the screen| a little| for a bit)?|about|randomly))?',phrase)
            or re.fullmatch(r'(?:move\s+'+mouse+r'(?:\s+around)?\s+in (?:a circle|circles)|circle\s+'+mouse+r')',phrase)):
        return {'kind':'circle'}
    direction=re.fullmatch(r'move\s+'+mouse+r'\s+(?:(\d{1,4})\s*(?:pixels?|px)\s+)?(?:to the\s+)?(left|right|up|down)(?:\s+(\d{1,4})\s*(?:pixels?|px))?',phrase)
    if direction and not (direction[1] and direction[3]):
        distance=int(direction[1] or direction[3] or 160)
        if 1<=distance<=2000:return {'kind':'direction','direction':direction[2],'distance':distance}
        return None
    point=re.fullmatch(r'move\s+'+mouse+r'\s+to\s+\(?\s*(-?\d{1,5})\s*,\s*(-?\d{1,5})\s*\)?',phrase)
    if point:return {'kind':'point','x':int(point[1]),'y':int(point[2])}
    if re.fullmatch(r'move\s+'+mouse+r'\s+to (?:the )?(?:screen cent(?:er|re)|cent(?:er|re) of (?:the |my )?screen)',phrase):
        return {'kind':'center'}
    return None


def contains(bounds, point):
    x,y,w,h=bounds
    return x<=point[0]<x+w and y<=point[1]<y+h


def movement_path(request, origin, displays):
    """Return physical screen pixels, keeping every point on an actual display.

    Displays are (left, top, width, height), with the primary display first.
    """
    current=next((d for d in displays if contains(d,origin)),None)
    if current is None:raise ValueError('The cursor is outside the available displays.')
    x,y=origin
    kind=request['kind']
    if kind=='circle':
        left,top,width,height=current
        radius=min(80,(width-1)//2,(height-1)//2)
        if radius<2:raise ValueError('The display is too small to move the cursor.')
        cx=min(max(x,left+radius),left+width-1-radius)
        cy=min(max(y,top+radius),top+height-1-radius)
        circle=[(round(cx+radius*math.cos(2*math.pi*i/40)),
                 round(cy+radius*math.sin(2*math.pi*i/40))) for i in range(41)]
        start=circle[0]
        approach=[(round(x+(start[0]-x)*i/8),round(y+(start[1]-y)*i/8)) for i in range(1,9)]
        retreat=[(round(start[0]+(x-start[0])*i/8),round(start[1]+(y-start[1])*i/8)) for i in range(1,9)]
        return approach+circle[1:]+retreat, .025
    if kind=='direction':
        dx,dy={'left':(-1,0),'right':(1,0),'up':(0,-1),'down':(0,1)}[request['direction']]
        left,top,width,height=current
        target=(min(max(round(x+dx*request['distance']),left),left+width-1),
                min(max(round(y+dy*request['distance']),top),top+height-1))
    elif kind=='point':target=(request['x'],request['y'])
    elif kind=='center':
        left,top,width,height=displays[0]
        target=(left+width//2,top+height//2)
    else:raise ValueError('Unknown mouse movement.')
    if not any(contains(d,target) for d in displays):raise ValueError('Those coordinates are outside the displays.')
    # A straight line between monitors can cross a gap. Avoid sending points in that gap.
    points=[(round(x+(target[0]-x)*i/16),round(y+(target[1]-y)*i/16)) for i in range(1,17)]
    return [p for p in points if any(contains(d,p) for d in displays)], .025


def perform_movement(request, backend, cursor, displays, monitor, cancel, *, event_factory=None):
    """Execute only movement events. The caller owns the input monitor and cancellation."""
    if event_factory is None:
        from freefall.act.events import OSEvent
        event_factory=OSEvent
    origin=cursor()
    points,interval=movement_path(request,origin,displays)
    if all(p==origin for p in points):raise ValueError('The cursor is already at that position or screen edge.')
    checked=False
    for point in points:
        if cancel.is_set() or monitor.killswitch.stopped:return False
        backend.post(event_factory('mouse_move',*point))
        if cancel.wait(interval):return False
        if not checked and max(abs(a-b) for a,b in zip(origin,point))>8:
            actual=cursor()
            if max(abs(a-b) for a,b in zip(actual,point))>3:
                raise RuntimeError('Windows did not move the cursor to the requested position.')
            checked=True
    if cancel.is_set() or monitor.killswitch.stopped:return False
    actual=cursor()
    if max(abs(a-b) for a,b in zip(actual,points[-1]))>3:
        raise RuntimeError('Windows did not move the cursor to the requested position.')
    return True


def windows_movement(request, cancel):
    """Use Freefall's Windows input backend and its listen-only interruption monitor."""
    import sys
    if sys.platform!='win32':raise RuntimeError('Mouse movement requires Windows.')
    from freefall.act.interrupt import UserInputMonitor
    from freefall.act.windows import WindowsBackend
    from freefall.capture.displays_win import cursor_position, list_displays
    from freefall.safety.killswitch import KillSwitch
    backend=WindowsBackend()
    displays=[(int(d.x),int(d.y),int(d.width_pt),int(d.height_pt)) for d in list_displays()]
    monitor=UserInputMonitor(KillSwitch(),on_user_input=lambda *_:cancel.set()).start()
    try:
        if monitor.error:raise RuntimeError('Could not start the mouse stop monitor: '+monitor.error)
        return perform_movement(request,backend,cursor_position,displays,monitor,cancel)
    finally:monitor.stop()
