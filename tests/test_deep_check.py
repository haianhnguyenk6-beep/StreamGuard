import json
import deep_check
import start_all


def test_readonly_deep_check_without_docker_or_input_data(tmp_path,monkeypatch):
    monkeypatch.setattr(deep_check,'ROOT',tmp_path)
    monkeypatch.setattr(deep_check,'SOURCES',{
        'credit_card':tmp_path/'data/kaggle/creditcard/creditcard.csv'})
    monkeypatch.setattr(deep_check,'check_web',lambda:{'status':'NOT_REACHABLE'})
    monkeypatch.setattr(deep_check,'check_docker',lambda:{'status':'NOT_INSTALLED'})
    monkeypatch.setattr(deep_check,'check_broker',lambda:{'status':'PORT_NOT_OPEN'})
    report=deep_check.run_audit(tmp_path/'reports/deep_check')
    assert report['kafka_live_e2e']=='NOT_VERIFIED'
    assert report['datasets']['credit_card']['status']=='MISSING'
    assert report['datasets']['cosmetics_source_coverage']['status']=='PARTIAL_MONTHS'
    assert (tmp_path/'reports/deep_check/DEEP_CHECK.json').is_file()
    assert 'Kafka' in (tmp_path/'reports/deep_check/DEEP_CHECK.md').read_text('utf8')


def test_one_click_website_launches_before_deep_diagnostics():
    source=(start_all.ROOT/'start_all.py').read_text('utf8')
    main=source[source.index('def main():'):]
    assert main.index('launch_website(py)')<main.index('launch_diagnostics(py)')
    assert main.index('launch_diagnostics(py)')<main.index('launch_addons(py,version)')
