"""Supported default-off Supervisor option for the fictional catalog trial."""


def catalog_followup_requested(options,*,paired_fictional):
    """No manual descriptor or option applies to a non-fictional launcher."""
    if type(options) is not dict or type(paired_fictional) is not bool:
        raise ValueError("Invalid fictional catalog provisioning")
    value = options.get("fictional_catalog_followup",False)
    if type(value) is not bool:
        raise ValueError("Invalid fictional catalog option")
    return value and paired_fictional and options.get("congregation_peer_transport") is True
