"""MCP adapter for assessment operations."""

from learning_services import assessment as service


def t_band_gate(st, args):
    return service.band_gate(st, args)


def t_checkpoint_record(st, args):
    return service.record_checkpoint(st, args)


def t_graduation(st, args):
    return service.graduation(st, args)


def t_verify_artifacts(st, args):
    return service.verify_artifacts(st, args)


def t_attach_artifact(st, args):
    return service.attach_artifact(st, args)


def t_list_artifacts(st, args):
    return service.list_artifacts(st, args)


def t_pass_band_manual(st, args):
    return service.pass_band_manual(st, args)
