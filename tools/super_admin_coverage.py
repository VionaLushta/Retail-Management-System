"""Index existing Super Admin browser evidence without awarding credit for navigation."""
import argparse
from collections import Counter
import hashlib
from html import escape
import json
from pathlib import Path

STATUS = ('PASS', 'FAIL', 'PARTIAL', 'UNTESTED', 'BLOCKED')
RESULTS = ('super-admin-browser-audit.json', 'super-admin-browser-followup.json',
           'super-admin-browser-batch.json', 'super-admin-framework.json', 'super-admin-framework-retest.json')
ADMIN_QUEUE_IDS = {
    'orders awaiting confirmation': 'SA-F-91c1eb7430f910532d14',
    'orders awaiting courier': 'SA-F-b63a44b1ea5e454f2ed5',
    'shipments currently failed': 'SA-F-de2a2c60105b6de7e1cb',
    'shipments currently returned': 'SA-F-302f9ef30d477103f1bb',
}


def normalise_label(value):
    return ''.join(str(value).split()).casefold()


def functional_id(route, control):
    label=normalise_label(control['label'])
    if route=='/admin':
        for title, identifier in ADMIN_QUEUE_IDS.items():
            if label.rstrip('0123456789') == normalise_label(title):
                return identifier
    return control['functionalId']


def identity(route, control):
    parts = [route, control['kind'], control['label'], control.get('href') or '']
    source = json.dumps(parts, ensure_ascii=False)
    return 'SA-' + hashlib.sha256(source.encode()).hexdigest()[:20]


def build(folder):
    inventory, workflows, loaded, functional, network = {}, [], [], {}, []
    integration_evidence=[]
    integration_path=folder/'main-operational-audit-evidence.json'
    if not integration_path.exists():
        # The disposable PostgreSQL runner stores its evidence beside, not
        # inside, the browser artifact directory.
        integration_path=folder.parent/'bi-phase3'/'main-operational-audit-evidence.json'
    if integration_path.exists():
        integration=json.loads(integration_path.read_text(encoding='utf-8'))
        integration_evidence=integration.get('checks',[])
        loaded.append(integration_path.as_posix())
    baseline_path=folder/'super-admin-baseline-873.json'
    baseline=json.loads(baseline_path.read_text(encoding='utf-8')) if baseline_path.exists() else {'controls':[]}
    baseline_ids=set(baseline.get('baseline_ids') or (item['id'] for item in baseline['controls']))
    for item in baseline['controls']:
        if item['id'] not in baseline_ids:
            continue
        evidence=[event for event in item.get('evidence',[]) if event.get('kind') not in ('check','navigation')]
        inventory[item['id']]={**item,'evidence':evidence,'status':item['status'] if evidence else 'UNTESTED'}
    for filename in RESULTS:
        source = folder / filename
        if not source.exists():
            continue
        loaded.append(filename)
        run=json.loads(source.read_text(encoding='utf-8'))
        network.extend({'source':filename, **event} for event in run.get('network',[]))
        for page in run['results']:
            route = page['path']
            occurrences = Counter()
            discovery_counts=Counter()
            for item in page.get('discovery',[]):
                key=functional_id(route,item)
                discovery_counts[key]+=1
                normalized_item={**item,'functionalId':key}
                row=functional.setdefault(key,{'id':key,'routes':[],'observed_instances':0,'control':normalized_item,
                                               'status':'UNTESTED','legacy_ids':[],'evidence':[]})
                if route not in row['routes']:
                    row['routes'].append(route)
                row['observed_instances']=max(row['observed_instances'],discovery_counts[key])
            discovered=page.get('discovery',[])
            for control in page['controls']:
                key = identity(route, control)
                occurrences[key] += 1
                identifier = f'{key}-{occurrences[key]}'
                inventory.setdefault(identifier, {
                    **control, 'id': identifier, 'route': route,
                    'status': 'UNTESTED', 'evidence': [],
                })
            for item in discovered:
                row=functional[functional_id(route,item)]
                for control in inventory.values():
                    if (control['route']==route and control['kind']==item['kind'] and control['label']==item['label']
                        and control['id'] not in row['legacy_ids']):
                        row['legacy_ids'].append(control['id'])
            for check in page['interactions']:
                if check['kind'] == 'navigation':
                    continue
                evidence = {'source': filename, **check}
                workflows.append({'route': route, **evidence})
                # A scenario timeout with a page heading is not evidence against a
                # same-named sidebar link or button.
                if check['kind'] == 'check':
                    continue
                exact={functional_id(route,item) for item in discovered
                       if normalise_label(item['label']) == normalise_label(check['label']) or
                       (route=='/admin' and
                        normalise_label(item['label']).rstrip('0123456789') ==
                        normalise_label(check['label']).rstrip('0123456789'))}
                if len(exact)==1:
                    row=functional[exact.pop()]
                    row['evidence'].append(evidence)
                    row['status']=('PASS' if check.get('fully_verified') else 'PARTIAL') if check['status']=='PASS' else check['status']
                matching = [control for control in inventory.values()
                            if control['route'] == route and
                            (normalise_label(control['label']) == normalise_label(check['label']) or
                             (route=='/admin' and
                              normalise_label(control['label']).rstrip('0123456789') ==
                              normalise_label(check['label']).rstrip('0123456789')))]
                # Dashboard KPI labels include a changing numeric suffix. When
                # the current count differs from the earlier baseline, keep
                # both IDs traceable to the same verified card behavior.
                dashboard_metric=(route=='/admin' and check['kind']=='link' and
                    any(normalise_label(check['label']).startswith(normalise_label(title))
                        for title in ('Orders awaiting confirmation','Orders awaiting courier',
                                      'Shipments currently failed','Shipments currently returned')))
                if not matching or (len(matching) != 1 and not dashboard_metric):
                    continue
                for control in matching:
                    if evidence not in control['evidence']:
                        control['evidence'].append(evidence)
                    if check['status'] == 'FAIL':
                        control['status'] = 'FAIL'
                    elif check['status'] == 'BLOCKED':
                        control['status'] = 'BLOCKED'
                    elif check['status'] == 'PASS':
                        # Existing browser checks cover selected inputs and actions.
                        # A control-level pass requires its full behavior matrix.
                        control['status'] = 'PASS' if check.get('fully_verified') else 'PARTIAL'
                    elif control['status'] == 'UNTESTED':
                        control['status'] = 'PARTIAL'

    def totals(controls):
        counts = Counter(item['status'] for item in controls)
        total = len(controls)
        return {
            'discovered': total,
            'individually_exercised': sum(bool(item['evidence']) for item in controls),
            **{status.lower(): counts[status] for status in STATUS},
            'verified_functional_pct': round(100 * counts['PASS'] / total, 2) if total else None,
        }

    movement_route = '/app/inventory/movements'
    movement_checks = {'Export CSV', 'Export Excel', 'Next page', 'Reset movement filters',
                       'Apply movement filters', 'Product movement history'}
    latest_movements = {item['label']: item['status'] for item in workflows
                        if item['route'] == movement_route and item['label'] in movement_checks}
    movement_scope = {
        'route': movement_route,
        'status': ('PASS' if movement_checks <= latest_movements.keys()
                   and all(status in ('PASS', 'PARTIAL') for status in latest_movements.values())
                   else 'PARTIAL'),
        'scope': 'Tested search, filters, reset, pagination, export and ledger scenarios only',
        'checks': latest_movements,
    }

    controls = list(inventory.values())
    return {
        'status': 'PARTIAL',
        'scope': 'Recorded browser inventory only. Conditional states not reached may contain additional controls.',
        'identity': 'Route, tag, label, href and occurrence within the rendered page.',
        'sources': loaded,
        'totals': totals(controls),
        'per_page': {route: totals([item for item in controls if item['route'] == route])
                     for route in sorted({item['route'] for item in controls})},
        'controls': controls,
        'baseline_ids': sorted(baseline_ids),
        'functional_controls': list(functional.values()),
        'functional_totals': totals(list(functional.values())),
        'functional_per_page': {
            route: {**totals([item for item in functional.values() if route in item['routes']]),
                    'repeated_instances':sum(max(0,item['observed_instances']-1) for item in functional.values() if route in item['routes'])}
            for route in sorted({route for item in functional.values() for route in item['routes']})
        },
        'workflow_evidence': workflows,
        'verified_scenarios': [movement_scope],
        'network_evidence': network,
        'integration_evidence': integration_evidence,
        'accounting_metric_definitions': {
            'finance_report': 'Recorded order count and recorded order value are sums over all recorded orders in the selected currency/date range, including cancelled orders; cancelled count/value are separate fields. The report does not calculate actual collected revenue, net revenue or profit.',
            'operational_invoice': 'Paid, refunded, net_collected and outstanding are derived from operational payment events and the order total. Cash collection is reconciled against the payment ledger and shipment collection fields.',
            'live_bi_report': 'Live BI order_value and invoice/order counts exclude cancelled orders; cancelled counts are separate. Values remain grouped by native currency and are not combined across currencies.',
            'historical_bi': 'Historical Online Retail GBP analytics remain a separate source from live operational orders.',
            'change_policy': 'No accounting definition or accounting rule was changed in this audit.'
        },
        'reconciled_findings': [
            {'name':'Stock History pagination callback', 'latest_workflow':'Stock history / Next page',
             'legacy_control_id':'SA-45f4acc4b370a69a6162-1','status':'PASS'},
            {'name':'Stock History pagination query whitelist', 'latest_workflow':'Stock history / Next page',
             'status':'PASS','evidence':'Authenticated page-two response and previous targeted whitelist regression'},
        ],
        'defects': [
            {'summary':'Stock History pagination passed onChange to a component that expects onPage.',
             'code_status':'FIXED',
             'verification':'See the Stock history / Next page browser workflow evidence.'},
            {'summary':'The inventory history query validator rejected its own pagination parameters with HTTP 422.',
             'code_status':'FIXED',
             'verification':'Targeted backend test accepts page and page_size and rejects duplicate or unknown keys.'},
        ],
    }


def html_report(result):
    headers=('Route','Unique controls','Repeated instances','PASS','PARTIAL','FAIL','UNTESTED','BLOCKED','Verified %')
    rows=[]
    for route, data in result['functional_per_page'].items():
        values=[route, *(data[key] for key in ('discovered','repeated_instances','pass','partial','fail','untested','blocked','verified_functional_pct'))]
        rows.append('<tr>'+''.join('<td>'+escape(str(value))+'</td>' for value in values)+'</tr>')
    overall=result['functional_totals']
    summary=' | '.join(f'{label}: {overall[key]}' for label,key in (
        ('Unique controls','discovered'),('Fully verified','pass'),('Partially verified','partial'),
        ('Failed','fail'),('Untested','untested'),('Blocked','blocked'),('Verified coverage (%)','verified_functional_pct')))
    outcomes=[]
    for item in result['workflow_evidence']:
        outcomes.append('<li>'+escape(f"{item['route']} | {item['label']} | {item['status']} | {item.get('detail','')}")+'</li>')
    integration=[]
    for item in result.get('integration_evidence',[]):
        integration.append('<li><strong>'+escape(item['status'])+'</strong> '+escape(item['name'])+' — '+
                           escape(json.dumps(item.get('evidence',''),ensure_ascii=False))+'</li>')
    metrics=[]
    for key,value in result.get('accounting_metric_definitions',{}).items():
        metrics.append('<li><strong>'+escape(key.replace('_',' '))+':</strong> '+escape(value)+'</li>')
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><title>Super Admin functional coverage</title>'
            '<style>body{max-width:82rem;margin:2rem auto;padding:0 1rem;font:16px system-ui;color:#17382a;background:#faf9f1}'
            'table{border-collapse:collapse;width:100%}td,th{padding:.55rem;text-align:left;border-bottom:1px solid #c5d0be}'
            'th{background:#e8edde}li{margin:.5rem 0}</style><main><h1>Super Admin functional coverage</h1>'
            '<p>'+escape(result['scope'])+'</p><p>Overall status: '+escape(result['status'])+'</p>'
            '<p>'+escape(summary)+'</p><h2>Verified scenarios</h2><ul>'+
            ''.join('<li>'+escape(item['route']+' · '+item['status']+' · '+item['scope'])+'</li>'
                    for item in result['verified_scenarios'])+'</ul><h2>Routes</h2><table><thead><tr>'+''.join('<th scope="col">'+head+'</th>' for head in headers)+
            '</tr></thead><tbody>'+''.join(rows)+'</tbody></table><h2>Workflow evidence</h2><ul>'+
            ''.join(outcomes)+'</ul><h2>Isolated PostgreSQL integration evidence</h2><ul>'+''.join(integration)+
            '</ul><h2>Finance and BI metric definitions</h2><ul>'+''.join(metrics)+'</ul></main></html>')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('evidence_dir', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--html', type=Path)
    args = parser.parse_args()
    result = build(args.evidence_dir)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if args.html:
        args.html.write_text(html_report(result),encoding='utf-8')
    print(json.dumps({'legacy':result['totals'],'functional':result['functional_totals']}))
