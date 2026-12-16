def pattern(search):
    """Build a literal substring pattern for LIKE with ESCAPE '!'."""
    return '%' + search.strip().replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
