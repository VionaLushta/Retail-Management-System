"""Interpretable user-neighbor and item-cosine recommenders."""
from collections import Counter, defaultdict
from math import sqrt


def rank_products(interactions, customer_id, variants):
    histories = {row['customer_id']: set(row['products']) for row in interactions}
    seen = histories.get(customer_id, set())
    buyers = defaultdict(set)
    for customer, products in histories.items():
        for product in products:
            buyers[product].add(customer)
    candidates = buyers.keys()-seen
    neighbors = Counter(customer for product in seen for customer in buyers[product] if customer!=customer_id)
    similarities = {customer: overlap/sqrt(len(seen)*len(histories[customer]))
                    for customer, overlap in neighbors.items()}
    peers = sorted(similarities, key=lambda customer: (-similarities[customer],customer))[:60]
    peer_weights, peer_counts = Counter(), Counter()
    for customer in peers:
        for product in histories[customer]-seen:
            peer_weights[product] += similarities[customer]
            peer_counts[product] += 1

    item_scores, shared_counts, matched_items = Counter(), Counter(), Counter()
    for seed in seen:
        overlap = Counter(product for customer in buyers[seed] for product in histories[customer]-seen)
        for product, shared in overlap.items():
            if shared >= 2:
                item_scores[product] = max(item_scores[product], shared/sqrt(len(buyers[seed])*len(buyers[product])))
                shared_counts[product] = max(shared_counts[product],shared)
                matched_items[product] += 1

    max_peer = max(peer_weights.values(),default=1)
    max_popularity = max((len(buyers[p]) for p in candidates),default=1)
    popularity = {p: len(buyers[p])/max_popularity for p in candidates}
    models = {
        'popularity': popularity.__getitem__,
        'items': item_scores.__getitem__,
        'peers': lambda p: peer_weights[p]/max_peer,
        'hybrid': lambda p: .35*peer_weights[p]/max_peer + .50*item_scores[p] + .15*popularity[p],
    }
    def explain(product, variant):
        signals = []
        if variant in ('peers','hybrid') and peer_counts[product]:
            signals.append(f'{peer_counts[product]} similar customers purchased it')
        if variant in ('items','hybrid') and shared_counts[product]:
            signals.append(f'up to {shared_counts[product]} customers also bought a product in your history')
        return '; '.join(signals) or f'Popularity fallback: {len(buyers[product])} identified customers bought it'

    result = {}
    for variant in variants:
        score = models[variant]
        top = sorted(candidates, key=lambda p: (-score(p),-len(buyers[p]),p))[:25]
        result[variant] = [{'product_id': p, 'matching_past_products': matched_items[p],
             'similar_buyers': peer_counts[p], 'shared_buyers': shared_counts[p],
             'affinity_score': round(score(p),4), 'explanation':
             f'{len(buyers[p])} identified customers bought it' if variant=='popularity' else explain(p,variant)}
            for p in top]
    return result
