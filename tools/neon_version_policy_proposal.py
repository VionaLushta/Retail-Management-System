"""INACTIVE proposal only. Not imported by any provisioning/runtime entry point.

Activation requires completed integration verification and separate owner approval
for a reviewed source change. There is deliberately no environment or CLI switch.
"""

PROPOSED_SERVER_VERSIONS = frozenset({'180006', '180007'})


def proposed_version_supported(server_version_num):
    """Pure offline predicate; accept only exact server-returned version strings."""
    return type(server_version_num) is str and server_version_num in PROPOSED_SERVER_VERSIONS
