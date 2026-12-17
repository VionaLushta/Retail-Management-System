"""Super Admin access to historical invoice analytics."""
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from . import bi_analytics as analytics
from . import bi_live, bi_readiness
from .bi_cache import historical
from .bi_models import HORIZONS
from .auth import require_roles
from .bi_exports import export_report
from .database import get_connection

router = APIRouter(prefix='/api/bi', tags=['business intelligence'],
                   dependencies=[Depends(require_roles('super_admin'))])
DB = Annotated[object, Depends(get_connection)]
Source = Literal['historical', 'live']
Module = Literal['forecast', 'segments', 'recommendations', 'basket', 'inventory',
                 'abc', 'anomalies', 'reports']


def report_window(db, start, end, *, complete_only=True):
    if start and end and start > end:
        raise HTTPException(422, 'Start date must be before or equal to end date.')
    try:
        return analytics.window(db, start, end, complete_only=complete_only)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def live_window(db, start, end, *, complete=False):
    profile = bi_live.capabilities(db)
    if not profile['ready']:
        return None
    if complete:
        last = datetime.now(timezone.utc).date()-timedelta(days=1)
        end = min(end or last,last)
    try:
        return {**bi_live.period(start,end), 'native_currency':profile['native_currency']}
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc


def report_rows(db, params, source):
    if not params:
        return []
    if source == 'live':
        return bi_live.report(db,params)
    return historical(db, ('reports',params['start'],params['end']),
                      lambda: analytics.daily_sales(db,params))


@router.get('/reports/export/{file_format}')
def download_report(file_format: Literal['csv', 'xlsx', 'pdf'], db: DB,
                    start: date | None = None, end: date | None = None, source: Source = 'historical'):
    params = (live_window(db,start,end) if source=='live' else
              report_window(db,start,end,complete_only=False))
    if source=='live' and params is None:
        raise HTTPException(409, 'Live order reporting is unavailable in this database profile.')
    data, media_type = export_report(report_rows(db,params,source), file_format, source=source, period=params)
    return Response(data, media_type=media_type, headers={
        'Content-Disposition': f'attachment; filename="retail-studio-{source}.{file_format}"'})


@router.get('/performance')
def model_performance(db: DB):
    params = report_window(db,None,None)
    if params is None:
        return {'rows': [],'period': None,'evaluated_at': None,
                'live_readiness':bi_readiness.check(db)}

    def evaluate():
        daily = report_rows(db,params,'historical')
        rows = []
        for horizon in HORIZONS:
            sales = analytics.forecast(daily,horizon)
            demand = analytics.inventory(db,params,horizon)
            for label, result in (('Sales',sales),('Inventory',demand)):
                evaluation = result['evaluation']
                if evaluation:
                    rows.append({'target': label,'horizon': horizon,'model': result['model'],
                                 'evaluation': evaluation})
        return {'rows': rows, 'period': {'start':params['start'],'end':params['end']},
                'evaluated_at': datetime.now(timezone.utc), 'days': len(daily),
                'recommendation_evaluation': recommendation_evaluation()}

    historical_result = historical(db,('performance',params['start'],params['end']),evaluate)
    return {**historical_result, 'live_readiness':bi_readiness.check(db)}


def recommendation_evaluation():
    # An immutable verification artifact is reported with its original sample and evaluation date.
    import json
    from pathlib import Path
    path = Path(__file__).with_name('bi_ranking_evaluation.json')
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None

@router.get('/{module}')
def get_module(module: Module, db: DB, start: date | None = None, end: date | None = None,
               horizon: Literal["7", "30", "90"] = "30",
               customer_id: Annotated[int | None, Query(gt=0, le=9223372036854775807)] = None,
               segment: Literal["Inactive", "New", "High value", "Loyal", "Other"] | None = None,
               abc_class: Literal["A", "B", "C"] | None = None, source: Source = "historical",
               strategy: Literal["peers", "items", "popularity", "hybrid"] = "peers"):
    if source == "live":
        if module not in ("reports","inventory","forecast"):
            raise HTTPException(422,"Live orders are available for forecasts, reports and inventory.")
        params = live_window(db,start or (end or datetime.now(timezone.utc).date())-timedelta(days=364)
                             if module=="forecast" else start,end,complete=module!="reports")
        if params is None:
            return {"rows":[],"period":None,"source":"live","available":False}
        if module=="reports":
            result = {"rows": report_rows(db,params,source)}
        else:
            calculate = bi_live.inventory if module=="inventory" else bi_live.forecast
            result = calculate(db,params,int(horizon))
        return {**result,"period":{"start":params["start"],"end":params["end"]},
                "source":"live","available":True}
    params = report_window(db, start, end, complete_only=module != 'reports')
    if params is None:
        return {'rows': [], 'period': None}
    if module == 'recommendations' and customer_id is None:
        raise HTTPException(422, 'A historical customer ID is required.')
    services = {
        'forecast': lambda: analytics.sales_forecast(db, params, int(horizon)),
        'segments': lambda: analytics.segmentation(db, {**params, 'segment': segment}),
        'recommendations': lambda: analytics.recommendations(db, params, customer_id, variant=strategy),
        'basket': lambda: analytics.basket(db, params),
        'inventory': lambda: analytics.inventory(db, params, int(horizon)),
        'abc': lambda: analytics.abc(db, {**params, 'abc_class': abc_class}),
        'anomalies': lambda: analytics.anomalies(db, params),
        'reports': lambda: report_rows(db,params,source),
    }
    key = (module,params['start'],params['end'],horizon,customer_id,segment,abc_class,strategy)
    result = (services[module]() if module in ('reports','inventory') else
              historical(db,key,services[module]))
    return {'period': {'start': params['start'], 'end': params['end']},
            **(result if isinstance(result, dict) else {'rows': result})}
