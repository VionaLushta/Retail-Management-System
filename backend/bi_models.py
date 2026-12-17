"""Calendar-based forecasting with strictly chronological model selection and evaluation."""
from datetime import timedelta
from statistics import mean

HORIZONS = (7, 30, 90)


def weekly_naive(history, horizon):
    return [history[-7 + i % 7] for i in range(horizon)]


def weekday_average(history, horizon):
    return [mean(history[-56+i::7]) for i in (i % 7 for i in range(horizon))]


def rolling_average(history, horizon):
    return [mean(history[-28:])] * horizon


def weighted_weekdays(history, horizon):
    weights = range(1, 9)
    return [sum(value * weight for value, weight in zip(history[-56+i::7], weights, strict=True))
            / sum(weights) for i in (i % 7 for i in range(horizon))]


def damped_weekday_average(history, horizon):
    baseline = weekday_average(history, horizon)
    reference = mean(history[-56:-14])
    ratio = min(1.35, max(.65, mean(history[-14:])/reference)) if reference else 1
    return [value*(1+(ratio-1)*.96**i) for i,value in enumerate(baseline)]


BASELINE_MODELS = {'Weekly naive': weekly_naive, 'Eight-week weekday average': weekday_average}
PRIOR_MODELS = {**BASELINE_MODELS, '28-day rolling average': rolling_average,
          'Recency-weighted weekday average': weighted_weekdays}
MODELS = {**PRIOR_MODELS, 'Damped weekday average': damped_weekday_average}


def errors(actual, predicted):
    differences = [abs(a-p) for a, p in zip(actual, predicted, strict=True)]
    return {'mae': round(mean(differences), 2),
            'wape_pct': round(100*sum(differences)/sum(abs(a) for a in actual), 2)
            if any(actual) else None}


def forecast(daily, horizon):
    # The most recent horizon is a holdout. Earlier rolling origins choose a model.
    values = [float(row['sales_gbp']) for row in daily]
    if len(values) < 56 + horizon:
        return {'rows': [], 'evaluation': None, 'model': None}
    split = len(values) - horizon
    origins = list(range(max(56, split-horizon-56), split-horizon+1, 7))
    validation = {
        name: sum(abs(actual-predicted) for origin in origins
                  for actual, predicted in zip(values[origin:origin+horizon],
                      predictor(values[:origin], horizon), strict=True))
        for name, predictor in MODELS.items()
    }
    model = min(MODELS, key=validation.get)
    previous = min(BASELINE_MODELS, key=validation.get)
    prior_phase = min(PRIOR_MODELS, key=validation.get)
    evaluation = {
        'start': daily[split]['date'], 'end': daily[-1]['date'],
        'model': errors(values[split:], MODELS[model](values[:split], horizon)),
        'baseline': errors(values[split:], weekly_naive(values[:split], horizon)),
        'previous': errors(values[split:], MODELS[previous](values[:split], horizon)),
        'previous_model': previous,
        'prior_phase': errors(values[split:],MODELS[prior_phase](values[:split],horizon)),
        'prior_phase_model': prior_phase,
        'candidates': {name: errors(values[split:], predictor(values[:split], horizon))
                       for name, predictor in MODELS.items()},
        'selection_folds': len(origins),
    }
    cutoff = daily[-1]['date']
    rows = [{'date': cutoff + timedelta(days=i), 'predicted_gbp': round(value, 2)}
            for i, value in enumerate(MODELS[model](values, horizon), 1)]
    return {'rows': rows, 'evaluation': evaluation, 'model': model, 'explanation': f'{model} was selected using {len(origins)} earlier rolling validation windows. The final period was reserved for evaluation.'}
