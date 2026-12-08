import csv
import io
import zipfile
from pathlib import Path
import pytest
import dataset_manager as dm


def make_csv(columns):
    return (','.join(columns)+'\n'+','.join('1' for _ in columns)+'\n').encode('utf-8')


@pytest.fixture
def temp_targets(tmp_path,monkeypatch):
    mapping={k:tmp_path/k/(p.name) for k,p in dm.TARGETS.items()}
    monkeypatch.setattr(dm,'TARGETS',mapping)
    return mapping


def test_import_retail_csv_to_correct_folder(temp_targets,tmp_path):
    src=tmp_path/'download.csv';src.write_bytes(make_csv(sorted(dm.REQUIRED['retail'])))
    r=dm.import_file(src,'retail')
    assert r['present'] and r['valid_header']
    assert temp_targets['retail'].exists()


def test_import_zip_only_matching_member(temp_targets,tmp_path):
    archive=tmp_path/'retail.zip'
    with zipfile.ZipFile(archive,'w') as z:
        z.writestr('folder/data.csv',make_csv(sorted(dm.REQUIRED['retail'])))
        z.writestr('random.txt','unrelated')
    assert dm.import_file(archive,'retail')['valid_header']


def test_zip_never_extracts_other_paths(temp_targets,tmp_path):
    archive=tmp_path/'retail.zip'
    with zipfile.ZipFile(archive,'w') as z:
        z.writestr('../../evil.csv','bad')
        z.writestr('folder/data.csv',make_csv(sorted(dm.REQUIRED['retail'])))
    dm.import_file(archive,'retail')
    assert not (tmp_path/'evil.csv').exists()


def test_bad_header_does_not_overwrite_prior_csv(temp_targets,tmp_path):
    old=temp_targets['credit'];old.parent.mkdir();old.write_bytes(b'old data')
    src=tmp_path/'creditcard.csv';src.write_bytes(b'wrong,columns\n1,2\n')
    with pytest.raises(ValueError):dm.import_file(src,'credit')
    assert old.read_bytes()==b'old data'
    assert not old.with_name(old.name+'.importing').exists()


def test_cosmetics_header_validation(temp_targets,tmp_path):
    src=tmp_path/'2019-Oct.csv';src.write_bytes(make_csv(sorted(dm.REQUIRED['cosmetics'])))
    assert dm.import_file(src,'cosmetics')['valid_header']


def test_bad_kind_rejected(temp_targets,tmp_path):
    src=tmp_path/'data.csv';src.write_bytes(b'x\n1\n')
    with pytest.raises(ValueError):dm.import_file(src,'hack')


def test_zip_duplicate_matching_members_rejected(temp_targets,tmp_path):
    archive=tmp_path/'retail.zip'
    with zipfile.ZipFile(archive,'w') as z:
        z.writestr('a/data.csv',make_csv(sorted(dm.REQUIRED['retail'])))
        z.writestr('b/data.csv',make_csv(sorted(dm.REQUIRED['retail'])))
    with pytest.raises(ValueError):dm.import_file(archive,'retail')


def test_missing_dataset_status(temp_targets):
    assert not dm.dataset_state('retail')['present']


def test_only_one_root_bat(tmp_path):
    root=Path(__file__).resolve().parents[1]
    assert [p.name for p in root.glob('*.bat')]==['START_ALL.bat']
    assert (root/'start_all.py').exists()
    assert (root/'start_addons.py').exists()
    assert not (root/'desktop_launcher.py').exists()
