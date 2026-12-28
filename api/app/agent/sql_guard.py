"""AST validation for model-authored SQL: aggregate-only, no files, no raw rows.

The model proposes SQL; this module decides whether it may run. DuckDB runs the
query on a hardened connection as a second layer, but every rule here is
independent of the model and fails closed.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

MAX_SQL_LENGTH = 8000


class SqlRejected(ValueError):
    """Query failed validation before execution."""

    def __init__(self, message: str, *, code: str = "invalid_sql") -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ColumnInfo:
    """Privacy class and numeric-ness of an exposed column."""

    sensitive: str = "normal"  # normal | patient_id | encounter_id | date
    numeric: bool = False


@dataclass(frozen=True)
class Source:
    """One FROM/JOIN source visible in a SELECT scope."""

    alias: str
    table: str | None
    columns: dict[str, ColumnInfo]


@dataclass
class Scope:
    """Resolved sources for one SELECT."""

    sources: list[Source]

    def find(self, qualifier: str) -> Source | None:
        return next((source for source in self.sources if source.alias == qualifier), None)

    def resolve(self, column: exp.Column) -> tuple[Source, ColumnInfo]:
        """Resolve a column reference to its source and privacy class."""
        if column.db or column.catalog:
            raise SqlRejected("schema-qualified columns are not allowed")
        name = column.name.lower()
        qualifier = column.table.lower()
        if qualifier:
            source = self.find(qualifier)
            if source is None:
                raise SqlRejected("unknown table alias")
            if name not in source.columns:
                raise SqlRejected("unknown or disallowed column")
            return source, source.columns[name]
        matches = [source for source in self.sources if name in source.columns]
        if len(matches) != 1:
            raise SqlRejected("columns must resolve to exactly one table; qualify them")
        return matches[0], matches[0].columns[name]


_BASE_COLUMNS: dict[str, dict[str, ColumnInfo]] = {
    "patients": {
        "patient_pseudo": ColumnInfo("patient_id"),
        "birth_date": ColumnInfo("date"),
        "death_date": ColumnInfo("date"),
        "gender": ColumnInfo(),
        "race": ColumnInfo(),
        "ethnicity": ColumnInfo(),
    },
    "conditions": {
        "patient_pseudo": ColumnInfo("patient_id"),
        "encounter_pseudo": ColumnInfo("encounter_id"),
        "start_date": ColumnInfo("date"),
        "stop_date": ColumnInfo("date"),
        "code": ColumnInfo(),
        "description": ColumnInfo(),
    },
    "medications": {
        "patient_pseudo": ColumnInfo("patient_id"),
        "encounter_pseudo": ColumnInfo("encounter_id"),
        "start_date": ColumnInfo("date"),
        "stop_date": ColumnInfo("date"),
        "rxnorm_code": ColumnInfo(),
        "drug_name": ColumnInfo(),
        "is_metformin": ColumnInfo(numeric=True),
    },
    "observations": {
        "patient_pseudo": ColumnInfo("patient_id"),
        "encounter_pseudo": ColumnInfo("encounter_id"),
        "obs_date": ColumnInfo("date"),
        "loinc_code": ColumnInfo(),
        "description": ColumnInfo(),
        "value_num": ColumnInfo(numeric=True),
        "value_text": ColumnInfo(),
        "unit": ColumnInfo(),
    },
}

_ALLOWED_AGGREGATES = frozenset({"COUNT", "SUM", "AVG"})
_BOOLEAN_OPERATORS = frozenset({"AND", "OR"})
_DATE_BUCKET_FUNCTIONS = frozenset(
    {
        "YEAR",
        "MONTH",
        "DAY",
        "QUARTER",
        "WEEK",
        "EXTRACT",
        "DATE_PART",
        "DATE_TRUNC",
        "TIMESTAMP_TRUNC",
        "DATEDIFF",
        "DATE_DIFF",
    }
)
_COARSE_DATE_UNITS = frozenset({"YEAR", "QUARTER", "MONTH"})
_FINE_DATE_FUNCTIONS = frozenset({"DAY", "WEEK"})
_DATE_UNIT_FUNCTIONS = frozenset(
    {"EXTRACT", "DATE_PART", "DATE_TRUNC", "TIMESTAMP_TRUNC", "DATEDIFF", "DATE_DIFF"}
)
_SCALAR_FUNCTIONS = frozenset(
    {
        "COALESCE",
        "NULLIF",
        "IFNULL",
        "IF",
        "CASE",
        "LOWER",
        "UPPER",
        "TRIM",
        "LTRIM",
        "RTRIM",
        "LENGTH",
        "CHAR_LENGTH",
        "SUBSTRING",
        "LEFT",
        "RIGHT",
        "CONCAT",
        "CONCAT_WS",
        "REPLACE",
        "ABS",
        "ROUND",
        "FLOOR",
        "CEIL",
        "CEILING",
        "POWER",
        "POW",
        "SQRT",
        "LN",
        "LOG",
        "EXP",
        "CAST",
        "CURRENT_DATE",
    }
    | _DATE_BUCKET_FUNCTIONS
)
_CAST_TYPES = frozenset(
    {
        "INT",
        "INTEGER",
        "BIGINT",
        "SMALLINT",
        "TINYINT",
        "DOUBLE",
        "FLOAT",
        "DECIMAL",
        "NUMERIC",
        "VARCHAR",
        "TEXT",
        "DATE",
        "BOOLEAN",
    }
)
_NUMERIC_TYPES = frozenset(
    {"INT", "INTEGER", "BIGINT", "SMALLINT", "TINYINT", "DOUBLE", "FLOAT", "DECIMAL", "NUMERIC"}
)
_NUMERIC_FUNCTIONS = frozenset(
    {
        "LENGTH",
        "CHAR_LENGTH",
        "YEAR",
        "MONTH",
        "DAY",
        "QUARTER",
        "WEEK",
        "EXTRACT",
        "DATE_PART",
        "DATEDIFF",
        "DATE_DIFF",
    }
)
_NUMERIC_ARG_FUNCTIONS = frozenset(
    {"ABS", "ROUND", "FLOOR", "CEIL", "CEILING", "POWER", "POW", "SQRT", "LN", "LOG", "EXP"}
)
_STRUCTURAL_BANS = (
    exp.Window,
    exp.Subquery,
    exp.Lateral,
    exp.Qualify,
    exp.Parameter,
    exp.Placeholder,
    exp.SessionParameter,
    exp.Bracket,
    exp.Dot,
    exp.Lambda,
    exp.Values,
    exp.Unnest,
    exp.TryCast,
    exp.Filter,
)


@dataclass(frozen=True)
class _Projection:
    alias: str
    expr: exp.Expression


def _func_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return node.name.upper()
    return node.sql_name().upper()


def _check_length(sql: object) -> str:
    if not isinstance(sql, str) or not sql.strip():
        raise SqlRejected("SQL must be a non-empty string")
    if len(sql) > MAX_SQL_LENGTH:
        raise SqlRejected("SQL is too long")
    return sql


def _parse_one(sql: str) -> exp.Select:
    try:
        statements = sqlglot.parse(sql, read="duckdb")
    except ParseError as exc:
        raise SqlRejected("SQL could not be parsed") from exc
    if len(statements) != 1 or statements[0] is None:
        raise SqlRejected("exactly one SQL statement is allowed")
    root = statements[0]
    if not isinstance(root, exp.Select):
        raise SqlRejected("only SELECT statements are allowed")
    return root


def _reject_select_features(select: exp.Select) -> None:
    for key in ("distinct", "qualify", "lateral", "into", "locks", "sample", "hint", "pivots"):
        if select.args.get(key):
            raise SqlRejected(f"unsupported SELECT feature: {key}")
    if select.args.get("offset"):
        raise SqlRejected("OFFSET is not allowed")
    if select.args.get("operation_modifiers"):
        raise SqlRejected("unsupported SELECT modifier")


def _cte_name(cte: exp.CTE, merged: dict[str, dict[str, ColumnInfo]]) -> tuple[str, exp.Select]:
    alias_node = cte.args.get("alias")
    name = (cte.alias_or_name or "").lower()
    if not name or name in _BASE_COLUMNS or name in merged:
        raise SqlRejected("invalid or duplicate CTE name")
    if alias_node is not None and alias_node.columns:
        raise SqlRejected("CTE column lists are not allowed")
    if not isinstance(cte.this, exp.Select):
        raise SqlRejected("CTEs must contain SELECT queries")
    return name, cte.this


def _resolve_ctes(select: exp.Select, env: dict[str, dict[str, ColumnInfo]]) -> dict[str, dict[str, ColumnInfo]]:
    with_clause = select.args.get("with_")
    if with_clause is None:
        return env
    if with_clause.args.get("recursive"):
        raise SqlRejected("recursive CTEs are not allowed")
    merged = dict(env)
    for cte in with_clause.expressions:
        name, query = _cte_name(cte, merged)
        merged[name] = _validate_query(query, merged, final=False)
    return merged


def _check_table_features(table: exp.Table) -> None:
    if table.args.get("sample") or table.args.get("pivots") or table.args.get("version"):
        raise SqlRejected("table sampling, pivots, and time travel are not allowed")


def _base_source(table: exp.Table) -> Source:
    name = table.name.lower()
    _check_table_features(table)
    if table.db or table.catalog:
        raise SqlRejected("schema-qualified tables are not allowed")
    if name not in _BASE_COLUMNS:
        raise SqlRejected("table is not available to the agent")
    alias_node = table.args.get("alias")
    if alias_node is not None and alias_node.columns:
        raise SqlRejected("table column aliases are not allowed")
    alias = (table.alias or name).lower()
    return Source(alias=alias, table=name, columns=_BASE_COLUMNS[name])


def _derived_source(node: exp.Subquery, env: dict[str, dict[str, ColumnInfo]]) -> Source:
    alias_node = node.args.get("alias")
    alias = (node.alias or "").lower()
    if not alias:
        raise SqlRejected("derived tables need an alias")
    if alias_node is not None and alias_node.columns:
        raise SqlRejected("derived table column lists are not allowed")
    if not isinstance(node.this, exp.Select):
        raise SqlRejected("derived tables must contain SELECT queries")
    columns = _validate_query(node.this, env, final=False)
    return Source(alias=alias, table=None, columns=columns)


def _source_from_node(
    node: exp.Expression, env: dict[str, dict[str, ColumnInfo]]
) -> Source:
    if isinstance(node, exp.Subquery):
        return _derived_source(node, env)
    if isinstance(node, exp.Table):
        name = node.name.lower()
        if node.db or node.catalog:
            raise SqlRejected("schema-qualified tables are not allowed")
        if name in env:
            _check_table_features(node)
            alias = (node.alias or name).lower()
            alias_node = node.args.get("alias")
            if alias_node is not None and alias_node.columns:
                raise SqlRejected("table column aliases are not allowed")
            return Source(alias=alias, table=None, columns=env[name])
        return _base_source(node)
    raise SqlRejected("only tables, CTEs, and derived SELECTs are allowed in FROM")


def _build_scope(
    select: exp.Select, env: dict[str, dict[str, ColumnInfo]]
) -> tuple[Scope, list[exp.Join]]:
    from_clause = select.args.get("from_")
    if from_clause is None or from_clause.this is None:
        raise SqlRejected("a FROM clause is required")
    sources = [_source_from_node(from_clause.this, env)]
    joins = list(select.args.get("joins") or [])
    if any(join.args.get("using") for join in joins):
        raise SqlRejected("JOIN ... USING is not allowed; use ON")
    for join in joins:
        sources.append(_source_from_node(join.this, env))
    aliases = [source.alias for source in sources]
    if len(set(aliases)) != len(aliases):
        raise SqlRejected("duplicate table aliases")
    return Scope(sources), joins


# ---------------------------------------------------------------------------
# Expression validation
# ---------------------------------------------------------------------------


def _is_in_bucket(node: exp.Expression, root: exp.Expression) -> bool:
    current: exp.Expression | None = node
    while current is not None:
        if isinstance(current, exp.Func) and _func_name(current) in _DATE_BUCKET_FUNCTIONS:
            return True
        if current is root:
            break
        current = current.parent
    return False


def _is_null_check(node: exp.Column) -> bool:
    parent = node.parent
    if not isinstance(parent, exp.Is):
        return False
    if parent.this is node and isinstance(parent.expression, exp.Null):
        return True
    return parent.expression is node and isinstance(parent.this, exp.Null)


def _check_column(node: exp.Column, scope: Scope, mode: str, root: exp.Expression) -> None:
    _, info = scope.resolve(node)
    if info.sensitive == "encounter_id":
        raise SqlRejected("encounter identifiers are not usable")
    if info.sensitive == "patient_id":
        if mode == "filter_internal" and _is_null_check(node):
            return
        if mode != "internal_output":
            raise SqlRejected("patient identifiers are not usable here")
        if node.find_ancestor(exp.AggFunc) is not None:
            raise SqlRejected("patient identifiers cannot be aggregated here")
    if info.sensitive == "date" and mode in {"output", "group_final"}:
        if not _is_in_bucket(node, root):
            raise SqlRejected("raw dates cannot be returned or grouped; use a date bucket")


def _contains_conditional(expr: exp.Expression | None) -> bool:
    if expr is None:
        return False
    return any(isinstance(node, (exp.Case, exp.If)) for node in expr.walk())


def _check_aggregate(node: exp.AggFunc, allow_aggregates: bool, scope: Scope) -> None:
    name = _func_name(node)
    if name not in _ALLOWED_AGGREGATES:
        raise SqlRejected(f"aggregate {name} is not allowed")
    if not allow_aggregates:
        raise SqlRejected("aggregates are not allowed in this clause")
    if node.find_ancestor(exp.AggFunc) is not None:
        raise SqlRejected("nested aggregates are not allowed")
    if _contains_conditional(node.this):
        raise SqlRejected("conditional expressions inside aggregates are not allowed")
    if isinstance(node, (exp.Sum, exp.Avg)):
        if not _numeric_with_scope(node.this, scope):
            raise SqlRejected("SUM/AVG require a numeric expression")
    if isinstance(node, exp.Count):
        distinct = isinstance(node.this, exp.Distinct)
        if distinct and len(node.this.expressions) != 1:
            raise SqlRejected("COUNT(DISTINCT ...) takes one expression")


def _date_unit(node: exp.Func) -> str | None:
    if isinstance(node, exp.Extract):
        unit = node.args.get("this")
        return unit.name.upper() if unit is not None else None
    if isinstance(node, exp.Anonymous) and node.name.upper() == "DATE_PART":
        first = node.expressions[0] if node.expressions else None
        if isinstance(first, exp.Literal) and first.is_string:
            return first.this.upper()
        return None
    unit = node.args.get("unit")
    if isinstance(unit, exp.Var):
        return unit.name.upper()
    return None


def _check_date_granularity(node: exp.Func, mode: str) -> None:
    if mode not in {"output", "group_final"}:
        return
    name = _func_name(node)
    if name in _FINE_DATE_FUNCTIONS:
        raise SqlRejected("date output must be at most month-granularity; use year/quarter/month")
    if name in _DATE_UNIT_FUNCTIONS and _date_unit(node) not in _COARSE_DATE_UNITS:
        raise SqlRejected("date output must be at most month-granularity; use year/quarter/month")


def _check_func(
    node: exp.Func, allow_aggregates: bool, scope: Scope, mode: str
) -> None:
    if isinstance(node, exp.AggFunc):
        _check_aggregate(node, allow_aggregates, scope)
        return
    name = _func_name(node)
    if name in _BOOLEAN_OPERATORS:
        return
    if name not in _SCALAR_FUNCTIONS:
        raise SqlRejected(f"function {name} is not allowed")
    if isinstance(node, exp.Cast):
        if not _cast_type_allowed(node):
            raise SqlRejected("cast target type is not allowed")
    _check_date_granularity(node, mode)


def _cast_type_allowed(node: exp.Cast) -> bool:
    to = node.args.get("to")
    if not isinstance(to, exp.DataType):
        return False
    return to.this.name.upper() in _CAST_TYPES


def _check_star(node: exp.Star) -> None:
    parent = node.parent
    if not isinstance(parent, exp.Count) or parent.this is not node:
        raise SqlRejected("* is only allowed inside COUNT(*)")


def _check_distinct(node: exp.Distinct) -> None:
    if not isinstance(node.parent, exp.Count):
        raise SqlRejected("DISTINCT is only allowed inside COUNT(DISTINCT ...)")


def _check_node(node: exp.Expression, scope: Scope, mode: str, root: exp.Expression, allow_agg: bool) -> None:
    if isinstance(node, _STRUCTURAL_BANS):
        raise SqlRejected(f"unsupported SQL construct: {type(node).__name__}")
    if isinstance(node, exp.Star):
        _check_star(node)
        return
    if isinstance(node, exp.Distinct):
        _check_distinct(node)
        return
    if isinstance(node, exp.Column):
        if isinstance(node.this, exp.Star):
            raise SqlRejected("wildcard columns are not allowed")
        _check_column(node, scope, mode, root)
        return
    if isinstance(node, exp.Func):
        _check_func(node, allow_agg, scope, mode)


def _validate_expr(
    expr: exp.Expression,
    scope: Scope,
    *,
    mode: str,
    allow_aggregates: bool,
) -> None:
    for node in expr.walk():
        _check_node(node, scope, mode, expr, allow_aggregates)


def _validate_join_on(join: exp.Join, scope: Scope) -> None:
    condition = join.args.get("on")
    if condition is None:
        return
    terms = list(condition.flatten()) if isinstance(condition, exp.And) else [condition]
    for term in terms:
        patient_columns = [
            node
            for node in term.walk()
            if isinstance(node, exp.Column) and scope.resolve(node)[1].sensitive == "patient_id"
        ]
        if not patient_columns:
            _validate_expr(term, scope, mode="filter", allow_aggregates=False)
            continue
        if not _is_patient_join_equality(term, scope):
            raise SqlRejected("patient identifiers may only join on equality with patient identifiers")


def _is_patient_join_equality(term: exp.Expression, scope: Scope) -> bool:
    if not isinstance(term, exp.EQ):
        return False
    left, right = term.this, term.expression
    if not isinstance(left, exp.Column) or not isinstance(right, exp.Column):
        return False
    left_info = scope.resolve(left)[1]
    right_info = scope.resolve(right)[1]
    return left_info.sensitive == "patient_id" and right_info.sensitive == "patient_id"


# ---------------------------------------------------------------------------
# Numeric and sensitivity inference
# ---------------------------------------------------------------------------


def _expr_info(expr: exp.Expression, scope: Scope) -> ColumnInfo:
    """Compute privacy class and numeric-ness for an expression over base/CTE columns."""
    sensitive = "normal"
    for node in expr.walk():
        if isinstance(node, exp.Column):
            _, info = scope.resolve(node)
            if info.sensitive == "patient_id":
                sensitive = "patient_id"
            elif info.sensitive == "encounter_id":
                sensitive = "encounter_id"
            elif info.sensitive == "date" and sensitive == "normal":
                if not _is_in_bucket(node, expr):
                    sensitive = "date"
    numeric = _numeric_with_scope(expr, scope) if sensitive == "normal" else False
    return ColumnInfo(sensitive=sensitive, numeric=numeric)


def _numeric_with_scope(expr: exp.Expression, scope: Scope) -> bool:
    if isinstance(expr, exp.Column):
        return scope.resolve(expr)[1].numeric
    if isinstance(expr, exp.Func):
        return _numeric_func_with_scope(expr, scope)
    return _numeric_operator(expr, scope)


def _numeric_operator(expr: exp.Expression, scope: Scope) -> bool:
    if isinstance(expr, (exp.Paren, exp.Neg)):
        return _numeric_with_scope(expr.this, scope)
    if isinstance(expr, exp.Literal):
        return not expr.is_string
    if isinstance(expr, exp.Null):
        return True
    if isinstance(expr, (exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod, exp.Pow)):
        right = expr.expression
        return _numeric_with_scope(expr.this, scope) and right is not None and _numeric_with_scope(right, scope)
    return False


def _numeric_cast(expr: exp.Cast, _scope: Scope) -> bool:
    return _cast_type_allowed(expr) and expr.args["to"].this.name.upper() in _NUMERIC_TYPES


def _numeric_case(expr: exp.Case, scope: Scope) -> bool:
    values = [item.args.get("true") for item in expr.args.get("ifs") or []]
    if expr.args.get("default") is not None:
        values.append(expr.args["default"])
    return bool(values) and all(
        value is not None and _numeric_with_scope(value, scope) for value in values
    )


def _numeric_if(expr: exp.If, scope: Scope) -> bool:
    return _numeric_with_scope(expr.args.get("true") or exp.Null(), scope) and _numeric_with_scope(
        expr.args.get("false") or exp.Null(), scope
    )


def _numeric_coalesce(expr: exp.Coalesce, scope: Scope) -> bool:
    return all(_numeric_with_scope(item, scope) for item in expr.expressions)


def _numeric_nullif(expr: exp.Nullif, scope: Scope) -> bool:
    return _numeric_with_scope(expr.this, scope) and _numeric_with_scope(
        expr.expression or exp.Null(), scope
    )


_SPECIAL_NUMERIC_HANDLERS = {
    exp.Cast: _numeric_cast,
    exp.Case: _numeric_case,
    exp.If: _numeric_if,
    exp.Coalesce: _numeric_coalesce,
    exp.Nullif: _numeric_nullif,
}


def _numeric_func_with_scope(expr: exp.Func, scope: Scope) -> bool:
    handler = _SPECIAL_NUMERIC_HANDLERS.get(type(expr))
    if handler is not None:
        return handler(expr, scope)
    name = _func_name(expr)
    if name in _NUMERIC_FUNCTIONS:
        return True
    if name in _NUMERIC_ARG_FUNCTIONS and expr.this is not None:
        return _numeric_with_scope(expr.this, scope)
    return False


# ---------------------------------------------------------------------------
# SELECT structure
# ---------------------------------------------------------------------------


def _projections(select: exp.Select) -> list[_Projection]:
    raw = list(select.expressions)
    if not raw:
        raise SqlRejected("SELECT needs output columns")
    projections: list[_Projection] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, exp.Alias):
            raise SqlRejected("every output column needs an explicit alias")
        alias = (item.alias or "").lower()
        if not alias or alias in seen:
            raise SqlRejected("output aliases must be non-empty and unique")
        seen.add(alias)
        projections.append(_Projection(alias=alias, expr=item.this))
    return projections


def _has_aggregate(expr: exp.Expression) -> bool:
    return any(isinstance(node, exp.AggFunc) for node in expr.walk())


def _is_patient_count(expr: exp.Expression, scope: Scope) -> bool:
    if not isinstance(expr, exp.Count) or not isinstance(expr.this, exp.Distinct):
        return False
    distinct = expr.this
    if len(distinct.expressions) != 1:
        return False
    argument = distinct.expressions[0]
    if not isinstance(argument, exp.Column):
        return False
    source, info = scope.resolve(argument)
    return (
        source.table == "patients"
        and argument.name.lower() == "patient_pseudo"
        and info.sensitive == "patient_id"
    )


def _validate_final_projections(
    projections: list[_Projection], scope: Scope
) -> dict[str, ColumnInfo]:
    counts = [item for item in projections if item.alias == "patient_count"]
    if len(counts) != 1 or not _is_patient_count(counts[0].expr, scope):
        raise SqlRejected(
            "output must include patient_count = COUNT(DISTINCT patients.patient_pseudo)"
        )
    columns: dict[str, ColumnInfo] = {"patient_count": ColumnInfo(numeric=True)}
    for item in projections:
        if item.alias == "patient_count":
            continue
        _validate_expr(item.expr, scope, mode="output", allow_aggregates=True)
        info = _expr_info(item.expr, scope)
        if info.sensitive != "normal":
            raise SqlRejected("output exposes a sensitive column")
        columns[item.alias] = info
    return columns


def _validate_internal_projections(
    projections: list[_Projection], scope: Scope
) -> dict[str, ColumnInfo]:
    columns: dict[str, ColumnInfo] = {}
    for item in projections:
        _validate_expr(item.expr, scope, mode="internal_output", allow_aggregates=False)
        info = _expr_info(item.expr, scope)
        if info.sensitive == "encounter_id":
            raise SqlRejected("encounter identifiers are not usable")
        columns[item.alias] = info
    return columns


def _replace_ordinal(item: exp.Expression, projections: list[_Projection]) -> exp.Expression:
    if not isinstance(item, exp.Literal) or item.is_string:
        return item
    try:
        index = int(item.this)
    except (TypeError, ValueError) as exc:
        raise SqlRejected("GROUP BY ordinal must be an integer") from exc
    if not 1 <= index <= len(projections):
        raise SqlRejected("GROUP BY ordinal is out of range")
    return projections[index - 1].expr.copy()


def _canonical(expr: exp.Expression, scope: Scope) -> str:
    def _qualify(node: exp.Expression) -> exp.Expression:
        if isinstance(node, exp.Column):
            source, _ = scope.resolve(node)
            return exp.column(node.name.lower(), table=source.alias, quoted=False)
        return node

    return expr.copy().transform(_qualify, copy=False).sql(dialect="duckdb")


def _group_items(select: exp.Select) -> list[exp.Expression]:
    group = select.args.get("group")
    if group is None:
        return []
    for key in ("rollup", "cube", "grouping_sets"):
        if group.args.get(key):
            raise SqlRejected("ROLLUP, CUBE, and GROUPING SETS are not allowed")
    items = list(group.expressions)
    for item in items:
        if isinstance(item, (exp.Rollup, exp.Cube, exp.GroupingSets)):
            raise SqlRejected("ROLLUP, CUBE, and GROUPING SETS are not allowed")
    return items


def _validate_group(
    select: exp.Select,
    projections: list[_Projection],
    scope: Scope,
    *,
    final: bool,
) -> None:
    items = _group_items(select)
    mode = "group_final" if final else "internal_group"
    resolved = [_replace_ordinal(item, projections) for item in items]
    for item in resolved:
        if _has_aggregate(item):
            raise SqlRejected("GROUP BY cannot contain aggregates")
        _validate_expr(item, scope, mode=mode, allow_aggregates=False)
    if final:
        _check_group_matches(projections, resolved, scope)


def _check_group_matches(
    projections: list[_Projection],
    resolved: list[exp.Expression],
    scope: Scope,
) -> None:
    group_keys = {_canonical(item, scope) for item in resolved}
    output_keys: set[str] = set()
    for projection in projections:
        if _has_aggregate(projection.expr):
            continue
        key = _canonical(projection.expr, scope)
        if key not in group_keys:
            raise SqlRejected("every non-aggregate output must be grouped")
        output_keys.add(key)
    if any(key not in output_keys for key in group_keys):
        raise SqlRejected("GROUP BY cannot include hidden expressions")


def _validate_having(select: exp.Select, scope: Scope, *, final: bool) -> None:
    having = select.args.get("having")
    if having is None:
        return
    _validate_expr(having.this, scope, mode="having", allow_aggregates=final)


def _resolve_order_item(
    expr: exp.Expression,
    projections: list[_Projection],
    scope: Scope,
) -> bool:
    if isinstance(expr, exp.Literal) and not expr.is_string:
        return _ordinal_in_range(expr, projections)
    aliases = {item.alias: item.expr for item in projections}
    if isinstance(expr, exp.Column) and not expr.table:
        return _order_by_alias(expr, aliases, scope)
    canonical = _canonical(expr, scope)
    return any(_canonical(item.expr, scope) == canonical for item in projections)


def _ordinal_in_range(expr: exp.Literal, projections: list[_Projection]) -> bool:
    try:
        index = int(expr.this)
    except (TypeError, ValueError):
        return False
    return 1 <= index <= len(projections)


def _order_by_alias(
    expr: exp.Column,
    aliases: dict[str, exp.Expression],
    scope: Scope,
) -> bool:
    name = expr.name.lower()
    if name not in aliases:
        return False
    source_matches = [source for source in scope.sources if name in source.columns]
    if not source_matches:
        return True
    if len(source_matches) != 1:
        return False
    source_column = exp.column(name, table=source_matches[0].alias, quoted=False)
    return _canonical(source_column, scope) == _canonical(aliases[name], scope)


def _validate_order(
    select: exp.Select,
    projections: list[_Projection],
    scope: Scope,
    *,
    final: bool,
) -> None:
    order = select.args.get("order")
    if order is None:
        return
    for ordered in order.expressions:
        expr = ordered.this
        if final:
            if not _resolve_order_item(expr, projections, scope):
                raise SqlRejected("ORDER BY may only use output columns or aliases")
            continue
        _validate_expr(expr, scope, mode="internal_order", allow_aggregates=False)


def _validate_limit(select: exp.Select) -> None:
    limit = select.args.get("limit")
    if limit is None:
        return
    expression = limit.args.get("expression")
    if not isinstance(expression, exp.Literal) or expression.is_string:
        raise SqlRejected("LIMIT must be a non-negative integer literal")
    try:
        value = int(expression.this)
    except (TypeError, ValueError) as exc:
        raise SqlRejected("LIMIT must be a non-negative integer literal") from exc
    if value < 0:
        raise SqlRejected("LIMIT must be a non-negative integer literal")


def _validate_where(select: exp.Select, scope: Scope, *, final: bool) -> None:
    where = select.args.get("where")
    if where is not None:
        mode = "filter" if final else "filter_internal"
        _validate_expr(where.this, scope, mode=mode, allow_aggregates=False)


def _validate_query(
    select: exp.Select,
    env: dict[str, dict[str, ColumnInfo]],
    *,
    final: bool,
) -> dict[str, ColumnInfo]:
    if not isinstance(select, exp.Select):
        raise SqlRejected("only SELECT queries are allowed")
    _reject_select_features(select)
    local_env = _resolve_ctes(select, env)
    scope, joins = _build_scope(select, local_env)
    for join in joins:
        _validate_join_on(join, scope)
    _validate_where(select, scope, final=final)
    projections = _projections(select)
    if final:
        columns = _validate_final_projections(projections, scope)
    else:
        columns = _validate_internal_projections(projections, scope)
    _validate_group(select, projections, scope, final=final)
    _validate_having(select, scope, final=final)
    _validate_order(select, projections, scope, final=final)
    _validate_limit(select)
    return columns


def validate_sql(sql: object) -> dict[str, ColumnInfo]:
    """Validate one model-authored aggregate query; raise SqlRejected on refusal."""
    text = _check_length(sql)
    root = _parse_one(text)
    return _validate_query(root, {}, final=True)
