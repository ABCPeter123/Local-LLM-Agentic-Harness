"""Pinned maintenance acceptance checks. Executed against a candidate source directory."""
import argparse
import math
import sys
import unittest
import json
import tempfile
from pathlib import Path


def memory_checks():
    from memory_rank import rank
    docs=['clamp value','database index','bound number','']
    expected=rank('bound input',docs)
    assert len(expected)==len(docs)
    assert expected[0]>0 and expected[1]==0
    assert all(math.isfinite(x) and -1e-12<=x<=1+1e-12 for x in expected)
    assert rank('bound input',iter(docs))==expected
    assert rank('',iter(docs))==[0.0]*len(docs)
    assert rank('',iter(()))==[]
    assert rank('bound input',iter(()))==[]
    assert rank('bound input',tuple(docs))==expected


def graph_checks():
    from project_graph import DependencyGraph, import_refs
    sources={'main.py':'from . import helper','helper.py':'x=1',
             'pkg/__init__.py':'','pkg/api.py':'from .. import helper\nfrom . import local',
             'pkg/local.py':'x=1','pkg/deep/__init__.py':'',
             'pkg/deep/api.py':'from .. import local\nfrom ... import helper'}
    g=DependencyGraph({p:import_refs(p,s) for p,s in sources.items()})
    assert g.outgoing['main.py']==set(),g.outgoing['main.py']
    assert g.outgoing['pkg/api.py']=={'pkg/local.py'},g.outgoing['pkg/api.py']
    assert g.outgoing['pkg/deep/api.py']=={'pkg/local.py'},g.outgoing['pkg/deep/api.py']
    assert 'pkg/api.py' in g.incoming['pkg/local.py']
    assert not g.incoming['helper.py']
    absolute=DependencyGraph({'main.py':import_refs('main.py','import helper'),'helper.py':[]})
    assert absolute.outgoing['main.py']=={'helper.py'}


def readiness_checks(scheduler_only=False):
    from project_runner import Project
    from project_dashboard import render
    with tempfile.TemporaryDirectory() as directory:
        base=Path(directory);work=base/'work';work.mkdir()
        (base/'check.py').write_text('pass',encoding='utf8')
        manifest=base/'project.json'
        manifest.write_text(json.dumps({'tasks':[{'id':key,'objective':'Task '+key,'depends':deps,'verify_python':'check.py'} for key,deps in [('first',[]),('independent',[]),('dependent',['first'])]]}),encoding='utf8')
        project=Project(work,manifest,base);data=project.load()
        def dashboard():
            project.save(data);return render(project,project.state/'dashboard.html').read_text(encoding='utf8')
        errors=[]
        def equal(scenario,subject,actual,expected):
            if actual!=expected:errors.append(f'{scenario}: {subject}: expected {expected!r}, got {actual!r}')
        def status(page,scenario,key,value):
            marker='<strong>'+key+'</strong>'
            if marker not in page:
                errors.append(f'{scenario}: dashboard row {key} is missing');return
            row=page.split(marker,1)[1].split('</tr>',1)[0]
            cells=row.split('<td>')
            actual=cells[2].split('</td>',1)[0] if len(cells)>2 else '<missing status>'
            equal(scenario,'dashboard '+key,actual,value)
        def scenario(label,ready,expected):
            equal(label,'Project.ready',project.ready(data),ready)
            if not scheduler_only:
                page=dashboard()
                for key,value in expected.items():status(page,label,key,value)
        scenario('Initially pending',['first','independent'],{'first':'ready','independent':'ready','dependent':'blocked'})
        data['tasks']['first']['status']='running'
        scenario('First task running',[],{'first':'running','independent':'blocked','dependent':'blocked'})
        data['tasks']['first']['status']='verified'
        scenario('First task verified',['independent','dependent'],{'first':'verified','independent':'ready','dependent':'ready'})
        for audit_status in ('failed','checking'):
            (project.state/'audit.json').write_text(json.dumps({'status':audit_status}),encoding='utf8')
            scenario('Audit '+audit_status,[],{'first':'verified','independent':'audit-blocked','dependent':'audit-blocked'})
        assert not errors,'; '.join(errors)



CASES={'memory-iterables':memory_checks,'relative-imports':graph_checks,'project-readiness':readiness_checks}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('case',choices=CASES);p.add_argument('mode',choices=('regression','acceptance','all','scheduler'));p.add_argument('--workspace',type=Path,required=True);a=p.parse_args()
    # Frozen driver runs outside candidate, but imports candidate modules.
    sys.path.insert(0,str(a.workspace.resolve(strict=True)))
    if a.mode=='scheduler' and a.case!='project-readiness':p.error('Scheduler check requires project-readiness')
    if a.mode in ('regression','all','scheduler'):
        suite=unittest.defaultTestLoader.loadTestsFromNames(['test_project_graph','test_project_upgrade','test_solution_memory'])
        if not unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful():return 2
    if a.mode in ('acceptance','all','scheduler'):
        try:
            if a.mode=='scheduler':readiness_checks(scheduler_only=True)
            else:CASES[a.case]()
        except (AssertionError,TypeError) as exc:
            print('ACCEPTANCE FAILED:',type(exc).__name__,str(exc),flush=True);return 1
        print('ACCEPTANCE PASSED:',a.case,flush=True)
    return 0

if __name__=='__main__':sys.exit(main())
