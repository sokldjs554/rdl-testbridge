"""Regression checks for the append-only pytest adapter and its evidence."""
import subprocess

import pytest

from rdl_testbridge.patching import generate_patch, verify_patch


SOURCE = '''def check_access(value, accepted):
    assert (value < 4) is accepted


def test_original():
    check_access(1, True)
'''
VECTORS = [{'value': 4, 'accepted': False}, {'value': 3, 'accepted': True}]


@pytest.fixture
def project(tmp_path):
    root = tmp_path / 'ip'
    testdir = root / 'tests'
    testdir.mkdir(parents=True)
    (testdir / 'test_access.py').write_text(SOURCE)
    return root


FILE = 'tests/test_access.py'


def proposal(project, vectors=VECTORS, entity='ctrl[1].mode'):
    return generate_patch(project, FILE, 'check_access', entity, vectors)


def test_deterministic_idempotent_and_preserves_checkout(project):
    patch = proposal(project)
    assert patch == proposal(project, list(reversed(VECTORS)))
    assert (project / FILE).read_text() == SOURCE
    result = verify_patch(project, FILE, patch)
    assert result['status'] == 'passed', result
    assert result['returncode'] == 0
    assert len(result['generated_tests']) == 2
    assert result['baseline']['passed'] == ['tests/test_access.py::test_original']
    assert len(result['after']['passed']) == 3
    assert (project / FILE).read_text() == SOURCE
    subprocess.run(['git', 'apply', '-'], input=patch, text=True, cwd=project, check=True)
    assert proposal(project) == ''


def test_one_bad_vector_fails_in_new_test(project):
    patch = proposal(project,[{'value': 5,'accepted': True}])
    report = verify_patch(project, FILE, patch)
    assert report['status'] == 'failed'
    assert report['returncode'] != 0
    assert report['after']['failed'] == report['generated_tests']


def test_full_preimage_checked_even_outside_context(project):
    patch = proposal(project)
    (project / FILE).write_text('# source drift\n' + SOURCE)
    report = verify_patch(project, FILE, patch)
    assert report['status'] == 'error'
    assert 'preimage' in report['stdout'].lower()


def test_rejects_unrelated_changes(project):
    patch = proposal(project) + '\n--- /dev/null\n+++ b/unrelated.py\n@@ -0,0 +1 @@\n+pass\n'
    assert verify_patch(project, FILE, patch)['status'] == 'error'


@pytest.mark.parametrize('bad_file',['../test.py','/tmp/test.py','tests/../tests/test_access.py'])
def test_rejects_traversal(project,bad_file):
    with pytest.raises(ValueError):
        generate_patch(project,bad_file,'check_access','field',VECTORS)


def test_refuses_symlinks(project):
    (project / 'linked.py').symlink_to(project / FILE)
    with pytest.raises(ValueError):
        generate_patch(project,'linked.py','check_access','field',VECTORS)
    assert verify_patch(project, FILE, proposal(project))['status'] == 'error'


@pytest.mark.parametrize('helper',['__import__("os")','does_not_exist','test_original'])
def test_requires_a_matching_two_argument_helper(project,helper):
    with pytest.raises(ValueError):
        generate_patch(project,FILE,helper,'field',VECTORS)


@pytest.mark.parametrize('vectors',[[{'value':True,'accepted':True}], [{'value':1,'accepted':0}], [{'value':3,'accepted':True},{'value':3,'accepted':False}]])
def test_invalid_vector_rejected(project,vectors):
    with pytest.raises(ValueError): proposal(project,vectors)


def test_skipped_tests_not_counted_as_verified(project):
    (project / FILE).write_text(SOURCE + '\nimport pytest\n@pytest.mark.skip(reason="not connected")\ndef test_skips(): pass\n')
    report = verify_patch(project, FILE, proposal(project))
    assert report['status'] != 'passed'
    assert report['baseline']['skipped'] == ['tests/test_access.py::test_skips']


def test_no_baseline_or_deselected_new_cases_cannot_pass(project):
    path = project / FILE
    path.write_text(SOURCE.split('def test_original')[0])
    assert verify_patch(project, FILE, proposal(project))['status'] != 'passed'
    path.write_text(SOURCE)
    (project / 'pytest.ini').write_text('[pytest]\naddopts = -k original\n')
    report = verify_patch(project, FILE, proposal(project))
    assert report['status'] != 'passed'


def test_missing_final_newline_and_crlf(project):
    target = project / FILE
    target.write_bytes(SOURCE.rstrip('\n').replace('\n','\r\n').encode())
    patch = proposal(project)
    assert verify_patch(project, FILE, patch)['status'] == 'passed'


def test_assertion_helper_returning_false_fails(project):
    target = project / FILE
    target.write_text('def check_access(value, accepted):\n    return False\n\ndef test_original(): pass\n')
    assert verify_patch(project, FILE, proposal(project))['status'] == 'failed'


def test_timeout_has_nonzero_return_code(project):
    (project / FILE).write_text(SOURCE + '\ndef test_slow():\n    import time\n    time.sleep(60)\n')
    result = verify_patch(project, FILE, proposal(project), timeout=1)
    assert result['status'] == 'error'
    assert result['returncode'] == 124
    assert result['stage'] == 'baseline'


def test_skip_and_missing_nodes_have_nonzero_verification_code(project):
    (project / 'pytest.ini').write_text('[pytest]\naddopts = -k original\n')
    report = verify_patch(project, FILE, proposal(project))
    assert report['returncode'] != 0
    assert report['after']['returncode'] == 0


def test_large_failing_output_is_bounded(project):
    (project / FILE).write_text(SOURCE + '\ndef test_log():\n    print("A" * 200000)\n    assert False\n')
    result = verify_patch(project, FILE, proposal(project))
    assert result['status'] == 'failed'
    assert len(result['stdout']) < 33_000
    assert 'truncated' in result['stdout']


def test_entity_is_data_and_existing_module_binding_is_preserved(project):
    entity = 'field]; print("do not insert")\n#'
    patch = proposal(project, entity=entity)
    assert 'print("do not insert")' not in patch
    name = next(line.split()[1].split('(')[0] for line in patch.splitlines() if line.startswith('+def '))
    target = project / FILE
    target.write_text(SOURCE + f'\n{name} = object()\n')
    with pytest.raises(ValueError, match='binding'):
        proposal(project, entity=entity)


def test_checkout_paths_with_spaces(project):
    nested = project / 'tests with spaces'
    nested.mkdir()
    dest = nested / 'test_mode.py'
    (project / FILE).rename(dest)
    file = dest.relative_to(project).as_posix()
    patch = generate_patch(project, file, 'check_access', 'control', VECTORS)
    report = verify_patch(project, file, patch)
    assert report['status'] == 'passed', report


def test_project_local_pythonpath_is_rebased_to_scratch(project, monkeypatch):
    lib = project / 'consumer_lib'
    lib.mkdir()
    (lib / 'observed.py').write_text('def observed(value): return value < 4\n')
    target = project / FILE
    target.write_text('from observed import observed\n' + SOURCE.replace('(value < 4)', 'observed(value)'))
    monkeypatch.setenv('PYTHONPATH', str(lib))
    result = verify_patch(project, FILE, proposal(project))
    assert result['status'] == 'passed', result['stdout']
