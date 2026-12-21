"""Load tested examples for narrowly defined, standard app requests."""
from pathlib import Path
import re


REFERENCE=Path(__file__).with_name('jarvis-reference')


def reference_page(task):
    # Custom designs and rules still go through the normal app generator.
    if not re.fullmatch(r'\s*(?:please\s+)?(?:make|build|create)\s+(?:a\s+)?'
                        r'(?:(?:standard|classic)\s+)?minesweeper\s+game\s+with\s+(?:a\s+)?'
                        r'(?:ui|user interface|graphical interface)[.!\s]*',task,re.I):return None
    try:
        html=(REFERENCE/'minesweeper.html').read_text(encoding='utf8')
        css=(REFERENCE/'minesweeper.css').read_text(encoding='utf8')
        js=(REFERENCE/'minesweeper.js').read_text(encoding='utf8')
    except OSError:return None
    style='<link rel="stylesheet" href="minesweeper.css">'
    script='<script src="minesweeper.js"></script>'
    if html.count(style)!=1 or html.count(script)!=1 or '</script' in js.lower():return None
    return html.replace(style,'<style>\n'+css+'\n</style>').replace(script,'<script>\n'+js+'\n</script>')
