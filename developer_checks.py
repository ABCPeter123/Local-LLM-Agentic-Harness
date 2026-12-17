"""Pinned maintenance acceptance checks. Executed against a candidate source directory."""
import argparse
import math
import sys
import unittest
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


CASES={'memory-iterables':memory_checks,'relative-imports':graph_checks}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('case',choices=CASES);p.add_argument('mode',choices=('regression','acceptance','all'));p.add_argument('--workspace',type=Path,required=True);a=p.parse_args()
    # Frozen driver runs outside candidate, but imports candidate modules.
    sys.path.insert(0,str(a.workspace.resolve(strict=True)))
    if a.mode in ('regression','all'):
        suite=unittest.defaultTestLoader.loadTestsFromNames(['test_project_graph','test_project_upgrade','test_solution_memory'])
        if not unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful():return 2
    if a.mode in ('acceptance','all'):
        try:CASES[a.case]()
        except (AssertionError,TypeError) as exc:
            print('ACCEPTANCE FAILED:',type(exc).__name__,str(exc),flush=True);return 1
        print('ACCEPTANCE PASSED:',a.case,flush=True)
    return 0

if __name__=='__main__':sys.exit(main())
