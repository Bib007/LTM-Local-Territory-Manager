"""Supported default-off Supervisor option for the fictional catalog trial."""


def catalog_followup_requested(options,*,paired_fictional):
    """No manual descriptor or option applies to a non-fictional launcher."""
    if type(options) is not dict or type(paired_fictional) is not bool:
        raise ValueError("Invalid fictional catalog provisioning")
    value = options.get("fictional_catalog_followup",False)
    if type(value) is not bool:
        raise ValueError("Invalid fictional catalog option")
    return value and paired_fictional and options.get("congregation_peer_transport") is True



def congregation_card_rehearsal_requested(options, *, paired_fictional):
    """Enable the common-pool listener only in an explicitly built paired test."""
    import os

    if type(options) is not dict or type(paired_fictional) is not bool:
        raise ValueError("Invalid fictional common-card provisioning")
    return (paired_fictional and options.get("congregation_peer_transport") is True
            and os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1"
            and os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL") == "1")
