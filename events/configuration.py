import re
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError


def validate_schema(schema):
    if not isinstance(schema, list) or len(schema) > 20:
        raise ValidationError("Configure a list of at most 20 custom fields.")
    keys = set()
    for field in schema:
        if not isinstance(field, dict) or set(field) - {"key", "label", "type", "required", "choices", "when"}:
            raise ValidationError("Each custom field needs key, label and type; only documented options are allowed.")
        key = field.get("key", "")
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", key) or key in keys:
            raise ValidationError("Custom field keys must be unique lowercase identifiers.")
        if not isinstance(field.get("label"), str) or not 1 <= len(field["label"]) <= 150:
            raise ValidationError("Every custom field needs a label of 1-150 characters.")
        if field.get("type") not in {"text", "long_text", "number", "date", "choice", "boolean"}:
            raise ValidationError("Unsupported custom field type.")
        if "required" in field and not isinstance(field["required"], bool):
            raise ValidationError("required must be true or false.")
        if field["type"] == "choice":
            choices = field.get("choices")
            if not isinstance(choices, list) or not 1 <= len(choices) <= 30 or any(
                not isinstance(choice, str) or not 1 <= len(choice) <= 100 for choice in choices
            ):
                raise ValidationError("Choice fields need 1-30 text options.")
        when = field.get("when")
        if when is not None and (
            not isinstance(when, dict) or set(when) != {"field", "equals"}
            or when["field"] not in keys or not isinstance(when["equals"], (str, bool, int))
        ):
            raise ValidationError("Conditions must reference an earlier field with a simple equals value.")
        keys.add(key)


def custom_field(spec, required=True):
    options = {"label": spec["label"], "required": required and spec.get("required", False)}
    field_type = spec["type"]
    if field_type == "boolean":
        return forms.BooleanField(**options)
    if field_type == "number":
        return forms.DecimalField(max_digits=12, decimal_places=2, **options)
    if field_type == "date":
        return forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), **options)
    if field_type == "choice":
        return forms.ChoiceField(choices=[("", "Choose an option")] + [(v, v) for v in spec["choices"]], **options)
    return forms.CharField(
        max_length=10000 if field_type == "long_text" else 500,
        widget=forms.Textarea(attrs={"rows": 3}) if field_type == "long_text" else forms.TextInput(), **options,
    )


def validate_answers(schema, answers, partial=False):
    validate_schema(schema)
    if not isinstance(answers, dict):
        raise ValidationError("Custom field answers must be an object.")
    cleaned = {}
    errors = []
    for spec in schema:
        when = spec.get("when")
        if when and str(cleaned.get(when["field"], "")).lower() != str(when["equals"]).lower():
            continue
        try:
            value = custom_field(spec, required=not partial).clean(answers.get(spec["key"]))
        except ValidationError as exc:
            errors.append(f"{spec['label']}: {' '.join(exc.messages)}")
        else:
            cleaned[spec["key"]] = str(value) if value is not None and not isinstance(value, (str, bool, int)) else value
    if errors:
        raise ValidationError(errors)
    return cleaned


def validate_rubric(rubric):
    if not isinstance(rubric, list) or len(rubric) > 10:
        raise ValidationError("A rubric is a list of at most 10 criteria.")
    keys = set()
    for item in rubric:
        if not isinstance(item, dict) or set(item) != {"key", "label", "weight"}:
            raise ValidationError("Each criterion needs key, label and weight.")
        if not isinstance(item["key"], str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", item["key"]) or item["key"] in keys:
            raise ValidationError("Rubric keys must be unique lowercase identifiers.")
        if not isinstance(item["label"], str) or not 1 <= len(item["label"]) <= 150:
            raise ValidationError("Rubric criteria need a short label.")
        if isinstance(item["weight"], bool) or not isinstance(item["weight"], (int, float)) or not 0 < item["weight"] <= 100:
            raise ValidationError("Criterion weights must be greater than zero and at most 100.")
        keys.add(item["key"])


def rubric_score(rubric, scores):
    if not isinstance(scores, dict):
        raise ValidationError("Rubric scores must be an object.")
    if any(isinstance(scores.get(item["key"]), bool) or not isinstance(scores.get(item["key"]), int) or not 1 <= scores[item["key"]] <= 5 for item in rubric):
        raise ValidationError("Score every rubric criterion from 1 to 5.")
    numerator = sum(Decimal(str(item["weight"])) * scores[item["key"]] for item in rubric)
    denominator = sum(Decimal(str(item["weight"])) for item in rubric)
    return int((numerator / denominator).quantize(Decimal("1"), rounding="ROUND_HALF_UP"))
