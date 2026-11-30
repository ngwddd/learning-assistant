"""Common argument validation with adapter-specific extension policy."""

from validate import SchemaError, validate


def input_schema(properties, required, *, allow_extensions):
    return {"type": "object", "properties": properties, "required": required,
            "additionalProperties": allow_extensions}


def check_arguments(arguments, schema):
    issues = validate(arguments, schema)
    if issues:
        raise SchemaError(issues)
