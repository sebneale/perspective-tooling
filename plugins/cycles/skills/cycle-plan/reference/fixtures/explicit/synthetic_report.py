"""Synthetic admissions report for the offline cycle corpora."""
import json


def report(version):
    cell = dict(decision='run', status='proved', level='release')
    tools = {}
    for tool, shapes in [('claude', ['ro']), ('codex', ['caller-ro','web-search'])]:
        run = {shape: dict(fresh_dir=cell.copy(), proof_dir=cell.copy()) for shape in shapes}
        tools[tool] = dict(version='1.2.3', contract_full=dict(status='ok'),
                           entry_points=dict(run=run, tier_run=dict(fresh_dir=dict(decision='skipped'))))
    return dict(schema='cli-admissions-report/1', router_version=version, tools=tools)


def answer(cfg, version):
    print(cfg.get('report_text', json.dumps(cfg.get('report', report(version)))))
    return cfg.get('report_exit', 0)
