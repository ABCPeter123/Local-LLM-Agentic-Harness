"""Short, evidence-based prompts for a second coding attempt."""
import re


def retry_guidance(feedback):
    """Suggest checks only when the verifier output indicates the issue."""
    text=str(feedback)
    if re.search(r'SyntaxError|invalid syntax|Expecting [\x27",]|truncated',text,re.I):
        return 'Return complete, syntactically valid source in the requested format. Check delimiters and indentation.'
    hints=[]
    if '"candidate_frame":' in text or '"raised":' in text:
        hints.append('The candidate raised an exception. Check the reported argument types and whether the task permits this input.')
    if re.search(r'expected (?:[A-Za-z_][\w.]*Error|[A-Za-z_][\w.]*Exception)\b',text,re.I):
        hints.append('A required exception was missing. Trace the invalid input and raise the specified exception on that path.')
    if 'AssertionError' in text or '"left":' in text or '"right":' in text:
        hints.append('Compare the reported actual and expected values. Check type, shape, order and formatting.')
    if 'unhashable type' in text:
        hints.append('Check the input type before using it as a dictionary key or set member.')
    if re.search(r'\b(?:IndexError|KeyError)\b',text):
        hints.append('Trace the failing index or key and check the boundary or missing-key case.')
    base=('Repair the cause of the failure. Trace the reported inputs and outputs through '
          'the current code. Check every stated requirement, including error cases. '
          'If the algorithm produces the same wrong result, change the algorithm.')
    return ' '.join([base,*hints[:2]])
