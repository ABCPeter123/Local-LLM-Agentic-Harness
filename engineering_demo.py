"""Reviewable sample engineering backlog for a JARVIS project reporting feature."""
import json
from pathlib import Path

REGRESSION = '''import unittest
suite=unittest.defaultTestLoader.loadTestsFromNames(['test_project_runner','test_project_upgrade','test_solution_memory','test_project_graph'])
assert unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful()
'''
METRICS = '''from project_metrics import summarize_tasks
rows={'a':{'status':'verified','model_calls':3,'tokens':101},'b':{'status':'pending'},'c':{'status':'interrupted','model_calls':2,'tokens':17},'d':{'status':'running'}}
expected={'total':4,'verified':1,'remaining':3,'model_calls':5,'tokens':118,'statuses':{'verified':1,'pending':1,'interrupted':1,'running':1}}
assert summarize_tasks(rows)==expected
assert summarize_tasks({})=={'total':0,'verified':0,'remaining':0,'model_calls':0,'tokens':0,'statuses':{}}
assert summarize_tasks({'x':{'status':'incomplete'}})['remaining']==1
assert rows['a']=={'status':'verified','model_calls':3,'tokens':101}
'''
DASHBOARD = '''import json,tempfile,re
from pathlib import Path
from project_runner import Project
from project_dashboard import render
from unittest.mock import patch
from project_metrics import summarize_tasks
with tempfile.TemporaryDirectory() as tmp:
    b=Path(tmp);w=b/'work';w.mkdir();(b/'check.py').write_text('pass')
    m=b/'project.json';m.write_text(json.dumps({'tasks':[{'id':'a','objective':'Example <test>','depends':[],'verify_python':'check.py'},{'id':'b','objective':'Another task','depends':['a'],'verify_python':'check.py'}]}))
    p=Project(w,m,b);data=p.load();data['tasks']['a'].update(status='verified',model_calls=4,tokens=123);p.save(data)
    page=render(p,p.state/'dashboard.html').read_text(encoding='utf8')
    expected=['Remaining tasks<strong>1</strong>','Historically verified<strong>1/2</strong>','Model calls<strong>4</strong>','Generated tokens<strong>123</strong>']
    missing=[fragment for fragment in expected if fragment not in page]
    actual=re.findall(r'<div class="metric">(.*?)</div>',page,re.S)
    assert not missing, 'Missing expected metric fragments: '+repr(missing)+'; actual metric fragments: '+repr([v[:180] for v in actual[:10]])
    assert 'Example &lt;test&gt;' in page and 'Example <test>' not in page
    import project_dashboard
    with patch.object(project_dashboard,'summarize_tasks',wraps=summarize_tasks) as summary:
        render(p,p.state/'dashboard.html')
        summary.assert_called_once_with(data['tasks'])
'''


def prepare_demo(directory):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    for name,source in [('regression',REGRESSION),('metrics',METRICS),('dashboard',DASHBOARD)]:
        (directory/(name+'.py')).write_text(source,encoding='utf8')
    spec={'regression':'regression.py','tasks':[
        {'id':'metrics','objective':'Create project_metrics.py with pure function summarize_tasks(rows), where rows maps task IDs to status records. Return exactly a dict with total (number of rows), verified (count with status verified), remaining (total minus verified), model_calls and tokens (sums, missing values default zero), and statuses (dict mapping every observed status to count; empty dict for empty rows). Do not mutate inputs. No dependencies beyond standard library.','files':['project_metrics.py'],'route':'fast','depends':[],'verify_python':'metrics.py'},
        {'id':'dashboard','objective':'Integrate project_metrics.summarize_tasks into project_dashboard.render in project_dashboard.py: import summarize_tasks directly and call once with the task rows. Use returned verified, total, model_calls and tokens to generate the existing summary metrics, and add a metric labeled Remaining tasks showing remaining. Preserve existing audit display, HTML escaping and output protections.','files':['project_dashboard.py'],'route':'compact','depends':['metrics'],'verify_python':'dashboard.py'}]}
    path=directory/'manifest.json';path.write_text(json.dumps(spec,indent=2),encoding='utf8');return path
